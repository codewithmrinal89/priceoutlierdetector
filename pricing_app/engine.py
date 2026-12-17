"""Part similarity and price anomaly engine.

Pipeline (all thresholds learned from the uploaded data):
1. Description variants   learn that BRK / BRAK / BRAKE etc. mean the same word.
2. Part-number matching   parts are comparable when part numbers are identical except the last 1-2 characters.
3. Description similarity fuzzy + TF-IDF similarity on the normalised descriptions; a Gaussian mixture
                          learns the cut-off between "same kind of part" and "different part".
4. Weight effect          robust regression learns how price scales with weight between matched parts.
5. Price anomalies        each part's price is compared with its peers; the flag threshold comes from the
                          spread of prices across the catalogue, and an Isolation Forest scores how unusual
                          each part is.
6. Recommendation         peer price, bounded by last sold price, maximum step increase and margin floor.
"""
from __future__ import annotations

import io
import os
import re
from collections import Counter, defaultdict

import numpy as np
import pandas as pd
from rapidfuzz import fuzz
from rapidfuzz.distance import Indel
from sklearn.ensemble import IsolationForest
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import HuberRegressor
from sklearn.mixture import GaussianMixture

TRAILING_CHARS = 2      # business rule: matching part numbers differ only in the last 1-2 characters
MIN_PREFIX = 5          # shared prefix must be at least this long
MIN_PEERS = 2

# --------------------------------------------------------------------------- loading

COLUMN_HINTS = {
    "part_no": [r"part", r"^pn$", r"item", r"material"],
    "description": [r"desc"],
    "price": [r"price"],
    "cost": [r"cost"],
    "cm_pct": [r"cm", r"margin"],
    "last_sold": [r"sold", r"last"],
    "weight": [r"weight", r"^wt$"],
    "uom": [r"uom", r"unit"],
}
EXCLUDE = {"part_no": r"desc", "price": r"cost|sold|last|cust", "weight": r"uom|unit"}


def read_price_list(data: bytes, filename: str) -> pd.DataFrame:
    if filename.lower().endswith((".xlsx", ".xls")):
        return pd.read_excel(io.BytesIO(data), dtype=str).fillna("")
    text = data.decode("utf-8-sig", errors="replace")
    first = text.split("\n", 1)[0]
    sep = "\t" if first.count("\t") > first.count(",") else ","
    return pd.read_csv(io.StringIO(text), sep=sep, dtype=str, keep_default_na=False)


def map_columns(columns) -> dict:
    found = {}
    for key, pats in COLUMN_HINTS.items():
        for c in columns:
            lc = str(c).strip().lower()
            if any(re.search(p, lc) for p in pats) and not (key in EXCLUDE and re.search(EXCLUDE[key], lc)):
                if c not in found.values():
                    found[key] = c
                    break
    return found


def to_number(s: pd.Series) -> pd.Series:
    s = s.astype(str).str.strip()
    neg = s.str.match(r"^\(.*\)$") | s.str.startswith("-")
    v = pd.to_numeric(s.str.replace(r"[$,%()\s-]", "", regex=True), errors="coerce")
    return v.where(~neg, -v)


def prepare(raw: pd.DataFrame, cols: dict) -> pd.DataFrame:
    if "part_no" not in cols or "price" not in cols:
        raise ValueError("The file needs a part number column and a price column. Found: " + ", ".join(map(str, raw.columns)))
    df = pd.DataFrame({"part_no": raw[cols["part_no"]].astype(str).str.strip()})
    df["description"] = raw[cols["description"]].astype(str).str.strip() if "description" in cols else ""
    df["price"] = to_number(raw[cols["price"]])
    df["cost"] = to_number(raw[cols["cost"]]) if "cost" in cols else np.nan
    df["cm_pct"] = to_number(raw[cols["cm_pct"]]) if "cm_pct" in cols else np.nan
    df["cm_pct"] = df["cm_pct"].fillna(100 * (df["price"] - df["cost"]) / df["price"])
    df["last_sold"] = to_number(raw[cols["last_sold"]]) if "last_sold" in cols else np.nan
    w = to_number(raw[cols["weight"]]) if "weight" in cols else pd.Series(np.nan, index=raw.index)
    uom = raw[cols["uom"]].astype(str).str.upper().str.strip() if "uom" in cols else pd.Series("LB", index=raw.index)
    df["weight_lb"] = (w * uom.map({"KG": 2.20462, "OZ": 1 / 16, "G": 1 / 453.6}).fillna(1.0)).where(w > 0)
    df = df[df["part_no"] != ""].reset_index(drop=True)
    df["pn_key"] = df["part_no"].str.upper().str.replace(r"[^A-Z0-9]", "", regex=True)
    return df


# --------------------------------------------------------------------------- 1. description variants

DOMAIN_DICT = {  # seed knowledge of common parts-catalogue abbreviations
    "ASM": "ASSEMBLY", "ASSY": "ASSEMBLY", "ASSEM": "ASSEMBLY", "SUPT": "SUPPORT", "SUPP": "SUPPORT",
    "GSKT": "GASKET", "BRK": "BRAKE", "BRKT": "BRACKET", "CONN": "CONNECTOR", "VLV": "VALVE", "CYL": "CYLINDER",
    "WSHR": "WASHER", "SCR": "SCREW", "FTG": "FITTING", "ADPT": "ADAPTER", "ADAPTOR": "ADAPTER",
    "CPLG": "COUPLING", "PNL": "PANEL", "CVR": "COVER", "IND": "INDICATOR", "ELB": "ELBOW", "TUBING": "TUBE",
    "STOPNUT": "STOP NUT", "LOCKNUT": "LOCK NUT", "ORING": "O RING", "PLT": "PLATE", "BRG": "BEARING",
    "GRD": "GUARD", "SPRG": "SPRING", "RTNR": "RETAINER", "INSUL": "INSULATION", "MTG": "MOUNTING",
    "PKG": "PACKING", "XFMR": "TRANSFORMER", "CBL": "CABLE", "GAGE": "GAUGE", "LH": "LEFT", "RH": "RIGHT",
    "HDL": "HANDLE", "LBL": "LABEL", "SPCR": "SPACER", "TERM": "TERMINAL", "LG": "LONG", "ELEC": "ELECTRICAL",
    "RECPT": "RECEPTACLE", "HARN": "HARNESS",
}
STOP = {"FOR", "TO", "X", "OF", "THE", "AND", "WITH", "ON", "W", "PER", "EA", "NEW", "REF", "IN", "BY", "AS", "NO"}
VOWELS = set("AEIOUY")


def _skeleton(w: str) -> str:
    s = w[0] + "".join(ch for ch in w[1:] if ch not in VOWELS)
    return re.sub(r"(.)\1+", r"\1", s)


def _is_subsequence(t: str, w: str) -> bool:
    it = iter(w)
    return all(ch in it for ch in t)


def _stem(x: str) -> str:
    return x[:-1] if len(x) > 4 and x.endswith("S") and not x.endswith(("SS", "US", "IS")) else x


def learn_variants(descriptions: pd.Series, pairs: pd.DataFrame | None = None) -> tuple[dict, pd.DataFrame]:
    """Learn which description words are abbreviations, truncations or misspellings of a more common word.

    A candidate is found by string pattern, then confirmed by evidence from the data:
    - sibling: the variant and the word appear in parts whose numbers differ only in the last characters;
    - context: both words appear next to the same other words in descriptions.
    Patterns that are safe on their own (long misspellings, long truncations, vowel-free abbreviations
    of 4+ letters) need no extra evidence.
    """
    toks = [re.findall(r"[A-Z]+", d) for d in descriptions.str.upper()]
    counts = Counter(w for t in toks for w in t)
    common = {w for w, _ in counts.most_common(25)}
    ctx = defaultdict(Counter)
    for t in toks:
        base = {DOMAIN_DICT.get(w, w) for w in t if len(w) > 2 and w not in STOP}
        for w in set(t):
            ctx[w].update(base - {w, DOMAIN_DICT.get(w, w)} - common)
    sib = defaultdict(set)
    if pairs is not None and len(pairs):
        for a, b in zip(pairs["a"], pairs["b"]):
            sib_a, sib_b = set(toks[a]), set(toks[b])
            for w in sib_a - sib_b:
                sib[w] |= sib_b
            for w in sib_b - sib_a:
                sib[w] |= sib_a
    canon_by_letter = defaultdict(list)
    for w, c in counts.items():
        if len(w) >= 4 and c >= 2 and w not in DOMAIN_DICT:
            canon_by_letter[w[0]].append((w, c))

    def evidence(t, w):
        if w in sib.get(t, ()):
            return "sibling parts"
        shared = set(ctx[t]) & set(ctx[w])
        if shared and len(shared) >= max(1, min(3, len(ctx[t]) // 3)):
            return "shared context (" + ", ".join(sorted(shared)[:3]) + ")"
        return None

    vmap, rows = {}, []
    for t, c in counts.items():
        if t in DOMAIN_DICT:
            vmap[t] = DOMAIN_DICT[t]
            rows.append((t, DOMAIN_DICT[t], "Domain dictionary", "catalogue abbreviation", c))
            continue
        if len(t) < 3 or t in STOP or c > 20:
            continue
        no_vowels = not any(ch in VOWELS for ch in t[1:])
        cands = []
        for w, cw in canon_by_letter.get(t[0], ()):
            if w == t or cw <= c or _stem(w) == _stem(t):
                continue
            safe = False
            if no_vowels and len(w) > len(t) and (_skeleton(t) == _skeleton(w) or _is_subsequence(t, w)) and cw >= 3:
                rule, pri, safe = "Abbreviation", 0, len(t) >= 4
            elif cw >= 2 * c and len(t) >= 4 and Indel.distance(t, w) == 1:
                rule, pri = "Spelling variant", 1
                safe = (len(t) < len(w) and len(t) >= 7) or len(t) >= 9
            elif cw >= 2 * c and len(t) >= 4 and w.startswith(t) and len(w) - len(t) >= 2:
                rule, pri, safe = "Truncation", 2, len(t) >= 6
            else:
                continue
            ev = evidence(t, w)
            if safe or ev:
                cands.append((pri, 0 if ev else 1, -cw, w, rule, ev or "pattern"))
        if cands:
            _, _, _, w, rule, ev = min(cands)
            vmap[t] = w
            rows.append((t, w, rule, ev, c))
    table = pd.DataFrame(rows, columns=["variant", "means", "learned as", "evidence", "times seen"])
    return vmap, table.sort_values(["learned as", "times seen"], ascending=[True, False]).reset_index(drop=True)


def normalize_description(s: str, vmap: dict) -> str:
    u = str(s or "").upper().replace("&", " AND ")
    words = []
    for w in re.findall(r"[A-Z]+|\d*\.?\d+(?:/\d+)?", u):
        for x in vmap.get(w, w).split():
            x = _stem(x)
            if x not in STOP:
                words.append(x)
    return " ".join(words)


def size_numbers(s: str) -> set:
    return set(re.findall(r"\d*\.?\d+(?:/\d+)?", s))


# --------------------------------------------------------------------------- 2-3. matching

def common_prefix_len(a: str, b: str) -> int:
    return len(os.path.commonprefix([a, b]))


def part_number_pairs(df: pd.DataFrame) -> pd.DataFrame:
    """All pairs whose part numbers are identical except for the last TRAILING_CHARS characters."""
    keys, n = df["pn_key"].tolist(), TRAILING_CHARS
    buckets = defaultdict(list)
    for i, k in enumerate(keys):
        for cut in range(0, n + 1):
            if len(k) - cut >= MIN_PREFIX:
                buckets[k[: len(k) - cut]].append(i)
    pairs = set()
    for i, k in enumerate(keys):
        stem = k[: len(k) - n]
        if len(stem) < MIN_PREFIX:
            continue
        for j in buckets.get(stem, ()):
            if j == i:
                continue
            a, b = keys[i], keys[j]
            L = max(len(a), len(b))
            if common_prefix_len(a, b) >= L - n and min(len(a), len(b)) >= L - n:
                pairs.add((min(i, j), max(i, j)))
    return pd.DataFrame(sorted(pairs), columns=["a", "b"])


def score_pairs(df: pd.DataFrame, m: pd.DataFrame) -> pd.DataFrame:
    keys = df["pn_key"].tolist()
    m = m.copy()
    if m.empty:
        return m.assign(desc_sim=[], size_match=[], pn_sim=[], match_score=[])
    desc = df["desc_norm"].tolist()
    tfidf = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5)).fit_transform([d or " " for d in desc])
    A, B = m["a"].to_numpy(), m["b"].to_numpy()
    cos = np.asarray(tfidf[A].multiply(tfidf[B]).sum(axis=1)).ravel() * 100
    tok = np.array([fuzz.token_set_ratio(desc[a], desc[b]) if desc[a] and desc[b] else 0 for a, b in zip(A, B)])
    m["desc_sim"] = np.round(0.5 * tok + 0.5 * cos, 1)
    m["size_match"] = [size_numbers(desc[a]) == size_numbers(desc[b]) for a, b in zip(A, B)]
    m["pn_sim"] = [round(100 * common_prefix_len(keys[a], keys[b]) / max(len(keys[a]), len(keys[b])), 1) for a, b in zip(A, B)]
    m["match_score"] = np.round(0.4 * m["pn_sim"] + 0.6 * m["desc_sim"], 1)
    return m.sort_values("match_score", ascending=False).reset_index(drop=True)


def learn_similarity_threshold(desc_sim: pd.Series) -> dict:
    """Two-component Gaussian mixture on description similarity of part-number matches."""
    x = desc_sim.to_numpy().reshape(-1, 1)
    if len(x) < 30:
        return {"peer": 60.0, "mismatch": 35.0, "means": (np.nan, np.nan)}
    gm = GaussianMixture(2, random_state=0).fit(x)
    hi = int(np.argmax(gm.means_.ravel()))
    grid = np.linspace(0, 100, 1001).reshape(-1, 1)
    post = gm.predict_proba(grid)[:, hi]
    cross = grid[np.argmax(post >= 0.5), 0]
    lo_mean, hi_mean = sorted(gm.means_.ravel())
    return {"peer": float(np.clip(round(cross, 1), 45, 85)), "mismatch": float(np.clip(round(lo_mean, 1), 15, 45)),
            "means": (round(lo_mean, 1), round(hi_mean, 1))}


def learn_weight_elasticity(df: pd.DataFrame, m: pd.DataFrame, peer_thr: float) -> tuple[float, int]:
    """Robust regression of log price ratio on log weight ratio across matched peers."""
    p, w = df["price"].to_numpy(), df["weight_lb"].to_numpy()
    sel = m[(m["desc_sim"] >= peer_thr)]
    a, b = sel["a"].to_numpy(), sel["b"].to_numpy()
    ok = (p[a] > 0) & (p[b] > 0) & (w[a] > 0) & (w[b] > 0) & (w[a] != w[b])
    if ok.sum() < 30:
        return 0.35, int(ok.sum())
    x = np.log(w[a][ok] / w[b][ok]).reshape(-1, 1)
    y = np.log(p[a][ok] / p[b][ok])
    hr = HuberRegressor(fit_intercept=False).fit(np.vstack([x, -x]), np.concatenate([y, -y]))
    return float(np.clip(hr.coef_[0], 0, 1)), int(ok.sum())


# --------------------------------------------------------------------------- 5-6. anomalies and recommendations

def _weighted_median(values, weights):
    o = np.argsort(values)
    v, w = np.asarray(values)[o], np.asarray(weights)[o]
    c = np.cumsum(w)
    return float(v[np.searchsorted(c, c[-1] / 2)])


def nice_price(x: float) -> float:
    return float(round(x)) if x >= 100 else round(x, 2)


def run_model(df: pd.DataFrame, min_cm_pct: float = 30.0, max_increase_pct: float = 50.0,
              excluded_variants: frozenset = frozenset()):
    """Fit the whole pipeline. Returns (results, matches, issues, learned)."""
    pairs = part_number_pairs(df)
    vmap, variants = learn_variants(df["description"], pairs)
    variants["use"] = ~variants["variant"].isin(excluded_variants)
    vmap = {k: v for k, v in vmap.items() if k not in excluded_variants}
    df = df.copy()
    df["desc_norm"] = df["description"].map(lambda s: normalize_description(s, vmap))
    m = score_pairs(df, pairs)
    thr = learn_similarity_threshold(m["desc_sim"]) if len(m) else {"peer": 60.0, "mismatch": 35.0, "means": (np.nan, np.nan)}
    elast, n_el = learn_weight_elasticity(df, m, thr["peer"])

    nb = defaultdict(list)
    for r in m.itertuples(index=False):
        nb[r.a].append((r.b, r.desc_sim, r.size_match))
        nb[r.b].append((r.a, r.desc_sim, r.size_match))
    price, cost, cm = df["price"].to_numpy(), df["cost"].to_numpy(), df["cm_pct"].to_numpy()
    wt, last = df["weight_lb"].to_numpy(), df["last_sold"].to_numpy()

    n = len(df)
    ref, lr, z, peer_n, avg_sim, diff_size = (np.full(n, np.nan) for _ in range(6))
    peers_txt = [""] * n
    for i in range(n):
        peers = [(j, d, sz) for j, d, sz in nb.get(i, []) if d >= thr["peer"] and price[j] > 0]
        peer_n[i] = len(peers)
        peers_txt[i] = ", ".join(df.at[j, "part_no"] for j, *_ in peers)
        if not (price[i] > 0) or len(peers) < MIN_PEERS:
            continue
        adj = []
        for j, d, sz in peers:
            f = float(np.clip((wt[i] / wt[j]) ** elast, 0.5, 2.0)) if wt[i] > 0 and wt[j] > 0 else 1.0
            adj.append(price[j] * f)
        ref[i] = _weighted_median(adj, [d ** 2 for _, d, _ in peers])
        lr[i] = np.log(price[i] / ref[i])
        mad = float(np.median(np.abs(np.log(np.array(adj) / ref[i]))))
        z[i] = lr[i] / (1.4826 * mad + 0.1)
        avg_sim[i] = np.mean([d for _, d, _ in peers])
        diff_size[i] = any(not sz for *_, sz in peers)

    has = ~np.isnan(lr)
    sigma = 1.4826 * float(np.median(np.abs(lr[has] - np.median(lr[has])))) if has.any() else 0.3
    flag_lr = float(np.clip(3 * sigma, np.log(1.3), np.log(3.0)))

    anomaly = np.full(n, np.nan)
    if has.sum() >= 20:
        X = np.column_stack([lr[has], np.clip(z[has], -20, 20), np.nan_to_num(cm[has], nan=np.nanmedian(cm)) / 100,
                             np.log10(price[has])])
        iso = IsolationForest(n_estimators=300, random_state=0).fit(X)
        s = -iso.score_samples(X)
        anomaly[has] = 100 * pd.Series(s).rank(pct=True).to_numpy()

    floor_k = 1 / (1 - min_cm_pct / 100)
    rows = []
    for i in range(n):
        flag, why, rec = "", [], np.nan
        if has[i] and lr[i] >= flag_lr and z[i] >= 2:
            flag = "Overpriced"
        elif has[i] and lr[i] <= -flag_lr and z[i] <= -2:
            flag = "Underpriced"
        elif cost[i] > 0 and price[i] > 0 and cm[i] < min_cm_pct:
            flag = "Below margin floor"
        conf = ""
        if flag in ("Overpriced", "Underpriced"):
            score = min(1, peer_n[i] / 4) * avg_sim[i] / 100 * (0.6 + 0.4 * anomaly[i] / 100)
            conf = "High" if score >= 0.55 else "Medium" if score >= 0.35 else "Low"
            ratio = price[i] / ref[i]
            pos = f"{ratio:.1f}× " if ratio >= 1 else f"{(1 - ratio) * 100:.0f}% below "
            why.append(f"List price ${price[i]:,.2f} is {pos}the ${ref[i]:,.2f} typical price of {int(peer_n[i])} similar parts "
                       f"(same part number apart from the last {TRAILING_CHARS} characters, description match ≥ {thr['peer']:.0f}%).")
            why.append(f"Anomaly score {anomaly[i]:.0f}/100 (higher than {anomaly[i]:.0f}% of priced parts).")
            if diff_size[i]:
                why.append("Some similar parts have different sizes in their descriptions; check they are comparable.")
            rec = ref[i]
            if flag == "Overpriced" and last[i] > rec and last[i] < price[i]:
                rec = last[i]
                why.append(f"Suggested price held at the last sold price ${last[i]:,.2f}.")
            if flag == "Underpriced" and rec > price[i] * (1 + max_increase_pct / 100):
                rec = price[i] * (1 + max_increase_pct / 100)
                why.append(f"Increase capped at {max_increase_pct:.0f}% in one step.")
        elif flag:
            conf = "High"
            rec = cost[i] * floor_k
            why.append(f"Margin {cm[i]:.1f}% is under the {min_cm_pct:.0f}% floor; suggested price restores it on cost ${cost[i]:,.2f}.")
        if flag:
            floor = cost[i] * floor_k if cost[i] > 0 else 0
            if rec < floor:
                rec = floor
                why.append(f"Kept at or above the {min_cm_pct:.0f}% margin floor (cost ${cost[i]:,.2f}).")
            rec = nice_price(rec)
            if cost[i] > 0:
                why.append(f"Margin {cm[i]:.1f}% now, {100 * (rec - cost[i]) / rec:.1f}% at the suggested price.")
        rows.append(dict(flag=flag, confidence=conf, recommended=rec, explanation=" ".join(why)))

    res = pd.concat([df[["part_no", "description", "desc_norm", "price", "cost", "cm_pct", "last_sold", "weight_lb"]],
                     pd.DataFrame({"peer_count": peer_n.astype(int), "peers": peers_txt, "reference": np.round(ref, 2),
                                   "log_ratio": lr, "peer_z": z, "anomaly_score": np.round(anomaly, 1)}),
                     pd.DataFrame(rows)], axis=1)
    res["change"] = (res["recommended"] - res["price"]).round(2)
    res["priority"] = np.where(res["flag"] == "", np.nan,
                               np.abs(np.log(res["recommended"] / res["price"])) * (res["anomaly_score"].fillna(100) / 100 + 0.5))

    learned = {
        "variants": variants, "vmap": vmap, "peer_threshold": thr["peer"], "mismatch_threshold": thr["mismatch"],
        "sim_means": thr["means"], "weight_elasticity": elast, "elasticity_pairs": n_el,
        "price_sigma": sigma, "flag_pct": float(np.exp(flag_lr) - 1) * 100, "n_pairs": len(m),
        "n_priced": int(has.sum()),
    }
    return res, m, data_issues(df, m, thr["mismatch"]), learned


def data_issues(df: pd.DataFrame, m: pd.DataFrame, mismatch_below: float) -> pd.DataFrame:
    rows = []
    pn, desc, price = df["part_no"], df["description"], df["price"]
    for r in m.itertuples(index=False):
        if r.desc_sim < mismatch_below:
            rows.append(("Part number / description mismatch", f"{pn[r.a]} | {pn[r.b]}",
                         f"Part numbers differ only at the end, but descriptions disagree ({r.desc_sim:.0f}% similar): "
                         f"'{desc[r.a]}' vs '{desc[r.b]}'"))
        elif r.desc_sim >= 95 and r.size_match and price[r.a] > 0 and price[r.b] > 0:
            gap = max(price[r.a], price[r.b]) / min(price[r.a], price[r.b]) - 1
            if gap >= 0.25:
                rows.append(("Possible duplicate priced differently", f"{pn[r.a]} | {pn[r.b]}",
                             f"Same description '{desc[r.a]}', prices ${price[r.a]:,.2f} vs ${price[r.b]:,.2f} ({gap:.0%} gap)"))
    for i in df.index:
        if df.at[i, "cost"] > 0 and df.at[i, "price"] > 0 and df.at[i, "cost"] > df.at[i, "price"]:
            rows.append(("Cost above price", pn[i], f"Cost ${df.at[i, 'cost']:,.2f} exceeds price ${df.at[i, 'price']:,.2f}"))
        if not df.at[i, "price"] > 0:
            rows.append(("Missing price", pn[i], "No usable list price"))
        if pd.isna(df.at[i, "weight_lb"]):
            rows.append(("Missing weight", pn[i], "Weight or unit of measure is blank"))
    return pd.DataFrame(rows, columns=["issue", "parts", "detail"])
