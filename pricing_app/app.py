"""PriceAlign: part similarity and pricing misalignment workbench.

Run:  streamlit run app.py
"""
from __future__ import annotations

import getpass
import html
import io
import json
import os
import re
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st

import engine as E

HERE = Path(__file__).resolve().parent
SAMPLE = HERE.parent / "dummy_test_data.csv"
DATA_DIR = Path(os.environ.get("PRICING_DATA_DIR", HERE / "decisions"))
FLAG_ICON = {"Overpriced": "🔺 Overpriced", "Underpriced": "🔻 Underpriced", "Below margin floor": "⚠️ Low margin"}
STATUS_ICON = {"Pending": "⏳ To review", "Approve": "✅ Approved", "Reject": "❌ Rejected", "Override": "✏️ Overridden"}
AUDIT_COLS = ["timestamp", "analyst", "part_no", "description", "issue", "action", "list_price", "suggested_price",
              "final_price", "note", "model_reason"]
NAV = [  # key, label, icon, step, hint
    ("load", "Load price list", ":material/database:", "Step 1", "CSV, TSV or Excel"),
    ("match", "Match similar parts", ":material/hub:", "Step 2", "Part-number prefix + meaning"),
    ("review", "Approve · reject · override", ":material/task_alt:", "Step 3", "One anomaly at a time"),
    ("audit", "Audit & export", ":material/table_view:", "Step 4", "Trail, updated price list"),
]
TEAL, MINT = "#0f5e57", "#5eead4"
esc = html.escape

st.set_page_config(page_title="PriceAlign", page_icon=":material/price_check:", layout="wide",
                   initial_sidebar_state="expanded")

# --------------------------------------------------------------------------- styles

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap');
@import url('https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@500;700&display=swap');
@import url('https://fonts.googleapis.com/css2?family=Material+Symbols+Rounded:opsz,wght,FILL,GRAD@24,500,0,0');
.stApp{background:#f2f6f6;font-family:'Plus Jakarta Sans',system-ui,sans-serif;color:#10302e}
.stApp h1,.stApp h2,.stApp h3,.stApp h4{font-family:'Plus Jakarta Sans',system-ui,sans-serif;letter-spacing:-.01em;color:#0c2b29}
header[data-testid="stHeader"]{background:transparent}
[data-testid="stMainMenu"],[data-testid="stAppDeployButton"]{display:none}
[data-testid="stExpandSidebarButton"]{background:#0f5e57;color:#fff;border-radius:10px}
[data-testid="stExpandSidebarButton"] *{color:#fff}
section[data-testid="stSidebar"]{min-width:270px}
.block-container{padding-top:1.2rem;padding-bottom:2rem;max-width:1500px}
.msi{font-family:'Material Symbols Rounded';font-weight:normal;font-style:normal;font-size:20px;line-height:1;display:inline-block;vertical-align:middle}

/* sidebar */
section[data-testid="stSidebar"]{background:linear-gradient(180deg,#0c3837 0%,#0a2a29 100%)}
section[data-testid="stSidebar"] *{color:#dcebe8}
section[data-testid="stSidebar"] hr{border-color:rgba(255,255,255,.12);margin:10px 0}
section[data-testid="stSidebar"] .stButton button{background:transparent;border:0;box-shadow:none;width:100%;
  justify-content:flex-start;padding:9px 14px;border-radius:10px;font-weight:600;min-height:42px}
section[data-testid="stSidebar"] .stButton button div{justify-content:flex-start}
section[data-testid="stSidebar"] .stButton button p{font-size:15px}
section[data-testid="stSidebar"] .stButton button:hover{background:rgba(255,255,255,.07)}
section[data-testid="stSidebar"] .stButton button[kind="primary"]{background:rgba(255,255,255,.11);box-shadow:inset 3px 0 0 #5eead4}
section[data-testid="stSidebar"] [data-baseweb="input"],section[data-testid="stSidebar"] [data-baseweb="base-input"]{background:rgba(255,255,255,.08) !important;border-color:rgba(255,255,255,.25) !important}
section[data-testid="stSidebar"] input{background:transparent !important;color:#fff !important;-webkit-text-fill-color:#fff}
section[data-testid="stSidebar"] [data-testid="stFileUploaderDropzone"]{background:rgba(255,255,255,.05);border:1px dashed rgba(255,255,255,.28)}
section[data-testid="stSidebar"] [data-testid="stFileUploaderDropzone"] button{background:#fff;color:#0f5e57}
section[data-testid="stSidebar"] [data-testid="stFileUploaderDropzone"] button *{color:#0f5e57}
.brand{display:flex;gap:12px;align-items:center;margin:4px 0 14px}
.brand .logo{width:42px;height:42px;border-radius:50%;background:conic-gradient(#5eead4 0 33%,#14806c 0 66%,#2dd4bf 0);display:grid;place-items:center}
.brand .logo span{width:16px;height:16px;border-radius:50%;background:#0b2e2d}
.brand b{font-size:19px;color:#fff;display:block;line-height:1.1}
.brand small{font-size:12px;color:#9cc7c0}
.side-label{font-size:12px;color:#9cc7c0 !important;margin:6px 2px 4px}
.filechip{font-size:12px;background:rgba(94,234,212,.1);border:1px solid rgba(94,234,212,.25);border-radius:8px;padding:6px 10px;margin:4px 0}

/* top bar */
.crumb{font-size:13px;color:#5d7a77;margin:0}
.ptitle{font-size:26px;font-weight:800;margin:0 0 6px;color:#0c2b29}
.st-key-topsearch input{border-radius:12px;background:#fff;border:1px solid #d6e2e0;padding-left:14px}

/* hero */
.st-key-hero{background-color:#0b3534;
  background-image:radial-gradient(rgba(255,255,255,.07) 1px,transparent 1px),linear-gradient(120deg,#0a3231 0%,#0e5650 58%,#12806b 100%);
  background-size:22px 22px,100% 100%;border-radius:22px;padding:34px 36px 26px;box-shadow:0 18px 40px -22px rgba(8,60,55,.65)}
.st-key-hero *{color:#fff}
.st-key-hero .pill{display:inline-flex;gap:8px;align-items:center;border:1px solid rgba(255,255,255,.28);background:rgba(255,255,255,.06);
  border-radius:999px;padding:5px 14px 5px 8px;font-size:13px;font-weight:600}
.st-key-hero .pill i{width:12px;height:12px;border-radius:50%;background:#5eead4;box-shadow:0 0 0 3px rgba(94,234,212,.25)}
.st-key-hero h1{font-size:clamp(28px,2.6vw,38px);font-weight:800;line-height:1.1;margin:18px 0 12px;color:#fff}
.st-key-hero h1 em{font-style:normal;color:#6ee7b7}
.st-key-hero p.lead{font-size:16px;line-height:1.6;color:#d7ece8 !important;max-width:620px}
.st-key-hero .stButton button{border-radius:12px;min-height:46px;font-weight:700;padding:0 20px}
.st-key-hero .stButton button[kind="primary"]{background:#ffffff !important;border:0 !important;box-shadow:0 8px 20px -6px rgba(0,0,0,.45)}
.st-key-hero .stButton button[kind="primary"] *{color:#0f5e57 !important}
.st-key-hero .stButton button[kind="primary"]:hover{background:#e6fbf5 !important}
.st-key-hero .stButton button[kind="secondary"]{background:rgba(255,255,255,.08) !important;border:1px solid rgba(255,255,255,.55) !important}
.st-key-hero .stButton button[kind="secondary"] *{color:#fff !important}
/* upload card */
.st-key-uploadbox{max-width:500px;margin:10px 0 6px;background:linear-gradient(135deg,#d9f7ec 0%,#b8efe0 100%);
  border-radius:20px;padding:18px 20px 16px !important;
  box-shadow:0 24px 48px -24px rgba(0,0,0,.55),0 0 0 4px rgba(94,234,212,.35)}
.st-key-hero .st-key-uploadbox p{color:#0c2b29}
.uphead{display:flex;align-items:center;gap:14px;margin-bottom:4px}
.uphead .msi{font-size:26px;background:#ffffff;color:#0f5e57 !important;border-radius:12px;padding:10px}
.st-key-hero .uphead b{display:block;font-size:18px;color:#0c2b29 !important}
.st-key-hero .uphead small{display:block;font-size:13px;color:#5b7470 !important}
.st-key-uploadbox [data-testid="stFileUploaderDropzone"]{background:#ffffff !important;border:1.5px dashed #5fc7b0 !important;
  border-radius:14px;padding:18px 20px !important;box-shadow:none;transition:background .15s,border-color .15s}
.st-key-uploadbox [data-testid="stFileUploaderDropzone"]:hover{background:#f4fbf9 !important;border-color:#14b8a6 !important}
.st-key-uploadbox [data-testid="stFileUploaderDropzone"] *{color:#46615e !important}
.st-key-uploadbox [data-testid="stFileUploaderDropzone"] svg{color:#0f5e57 !important;fill:#0f5e57}
.st-key-uploadbox [data-testid="stFileUploaderDropzone"] button{background:#0f5e57 !important;border:0 !important;min-height:42px;
  padding:0 20px;border-radius:10px;box-shadow:0 8px 16px -10px rgba(15,94,87,.9)}
.st-key-uploadbox [data-testid="stFileUploaderDropzone"] button *{color:#fff !important;font-weight:700}
.st-key-uploadbox [data-testid="stFileUploaderFile"] *{color:#0c2b29 !important}
.how{background:rgba(6,36,35,.55);border:1px solid rgba(255,255,255,.12);border-radius:16px;overflow:hidden;box-shadow:0 20px 40px -20px rgba(0,0,0,.5)}
.how .bar{display:flex;gap:7px;align-items:center;padding:12px 16px;border-bottom:1px solid rgba(255,255,255,.1);font-size:13px;font-weight:700}
.how .bar i{width:10px;height:10px;border-radius:50%;display:inline-block}
.how .body{padding:18px 18px 20px}
.how .row{display:grid;grid-template-columns:120px 1fr;gap:12px;align-items:center}
.how .lab{font-size:11px;font-weight:800;letter-spacing:.04em;color:#a8d5ce !important}
.how .mono{font-family:'JetBrains Mono',monospace;background:rgba(255,255,255,.06);border:1px solid rgba(255,255,255,.14);border-radius:8px;padding:8px 12px;font-weight:700}
.how .note{font-size:12px;color:#a8d5ce !important;margin:6px 0 12px 132px}
.how .chip{font-family:'JetBrains Mono',monospace;font-size:11px;font-weight:700;border:1px solid rgba(94,234,212,.6);border-radius:6px;padding:3px 8px;margin-right:6px;display:inline-block;background:rgba(94,234,212,.08)}
.how .out{background:#fff;border-radius:12px;padding:12px 14px;margin-top:6px}
.how .out *{color:#0c2b29 !important}
.how .out .tag{font-family:'JetBrains Mono',monospace;font-size:11px;font-weight:700;background:#e0f5ef;border:1px solid #b7e6d9;border-radius:6px;padding:2px 10px;display:inline-block;margin-bottom:6px;color:#0f5e57 !important}
.steps{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin-top:26px}
.steps div{position:relative;border:1px solid rgba(255,255,255,.16);background:rgba(255,255,255,.05);border-radius:12px;padding:12px 12px 12px 56px;min-height:58px}
.steps .ic{position:absolute;left:12px;top:12px;width:34px;height:34px;border-radius:10px;background:rgba(94,234,212,.15);display:grid;place-items:center}
.steps .n{position:absolute;left:34px;top:4px;width:18px;height:18px;border-radius:50%;background:#5eead4;color:#0b3534 !important;font-size:11px;font-weight:800;display:grid;place-items:center}
.steps b{font-size:14px;display:block}
.steps small{font-size:12px;color:#c4e3dd !important}
@media(max-width:1100px){.steps{grid-template-columns:repeat(2,minmax(0,1fr))}}

/* similar parts table */
.simtbl{max-height:440px;overflow:auto;border:1px solid #e3ebe9;border-radius:12px;margin:4px 0 10px}
.simtbl table{width:100%;border-collapse:collapse;font-size:12.5px;line-height:1.35;table-layout:auto}
.simtbl th{position:sticky;top:0;z-index:1;background:#f4f8f7;color:#46615e;font-weight:700;font-size:11.5px;
  text-align:left;padding:8px 8px;border-bottom:1px solid #e3ebe9;white-space:nowrap}
.simtbl td{padding:7px 8px;border-bottom:1px solid #eef3f2;vertical-align:top;color:#0c2b29}
.simtbl td.tx{min-width:130px;word-break:break-word}
.simtbl td.mut{color:#5b7470}
.simtbl td.pn{white-space:nowrap}
.simtbl td.pn{font-family:ui-monospace,Consolas,monospace;font-size:12px}
.simtbl td.sc,.simtbl td.nm{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}
.simtbl th:nth-child(n+4){text-align:right}
.simtbl td.up{color:#b42318}.simtbl td.dn{color:#0f8a74}
.simtbl tr:hover td{background:#f0fbf8}
.simtbl tr.anom td{background:#fde8e4;font-weight:600}
.simtbl tr.anom td:first-child{box-shadow:inset 4px 0 0 #e8452c}
.simtbl tr.anom:hover td{background:#fbd9d2}

.kpis.lone{margin:6px 0 14px}
.kpis.lone .kpi{box-shadow:none;border:1px solid #e3ebe9;background:#fafcfb}
.kpis.lone .kpi b{font-size:26px}

/* next action highlighting */
@keyframes pulse{0%{box-shadow:0 0 0 0 rgba(45,212,191,.65)}70%{box-shadow:0 0 0 12px rgba(45,212,191,0)}100%{box-shadow:0 0 0 0 rgba(45,212,191,0)}}
.st-key-navnext button{border:1.5px solid #5eead4 !important;background:rgba(94,234,212,.14) !important;animation:pulse 2s infinite}
.st-key-navnext button::after{content:"NEXT";margin-left:auto;font-size:10px;font-weight:800;letter-spacing:.08em;background:#5eead4;color:#0b3534;border-radius:999px;padding:2px 8px}
.st-key-nextbar{background:linear-gradient(90deg,#e4faf3,#cdf3e8);border:2px solid #14b8a6;border-radius:16px;padding:14px 18px;margin:0 0 18px;animation:pulse 2.2s infinite}
.nb{display:flex;gap:14px;align-items:center}
.nb .msi{font-size:28px;background:#0f5e57;color:#fff;border-radius:12px;padding:9px}
.nb small{display:block;font-size:11px;font-weight:800;letter-spacing:.08em;color:#0f8a74}
.nb b{display:block;font-size:19px;color:#0c2b29;line-height:1.25}
.nb .sub{display:block;font-size:13px;color:#46615e}
.st-key-nextbar .stButton button,.st-key-nextbar .stDownloadButton button{min-height:54px;font-size:16px;font-weight:800;border-radius:12px;
  background:#0f5e57 !important;border:0 !important;box-shadow:0 10px 20px -10px rgba(15,94,87,.8)}
.st-key-nextbar .stButton button *,.st-key-nextbar .stDownloadButton button *{color:#fff !important}
.st-key-glowbtn button{animation:pulse 2s infinite;min-height:50px !important;font-size:16px !important}
.st-key-decbox.nextup{}
.st-key-decbox{border:2px solid #14b8a6 !important;background:#f0fbf8 !important;animation:pulse 2.2s infinite}
.st-key-decbox .stButton button[kind="primary"]{min-height:50px;font-size:15px;font-weight:800}
.decnext{font-size:12px;font-weight:800;letter-spacing:.06em;color:#0f8a74;margin-bottom:6px}
.steps div.next{border:2px solid #5eead4 !important;background:rgba(94,234,212,.16) !important}
.steps div.next::after{content:"NEXT";position:absolute;right:10px;top:10px;font-size:10px;font-weight:800;letter-spacing:.08em;background:#5eead4;color:#0b3534 !important;border-radius:999px;padding:2px 8px}
.steps div.cur{border-color:rgba(255,255,255,.5) !important}
.steps div.done .n{background:#a7f3d0}
@media (prefers-reduced-motion: reduce){*{animation:none !important}}

/* cards */
.kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:16px;margin:20px 0 8px}
.kpi{background:#fff;border:1px solid #e1eae8;border-radius:16px;padding:18px 20px;box-shadow:0 1px 2px rgba(16,48,46,.04)}
.kpi .h{display:flex;gap:10px;align-items:center;color:#46615e;font-weight:600;font-size:14px}
.kpi .h span.msi{background:#e3f4ef;color:#0f5e57;border-radius:9px;padding:6px}
.kpi b{display:block;font-size:30px;font-weight:800;margin:12px 0 2px;color:#0c2b29}
.kpi small{color:#6b827f;font-size:13px}
.kpi small.acc{color:#0f8a74;font-weight:600}
@media(max-width:1100px){.kpis{grid-template-columns:repeat(2,minmax(0,1fr))}}
div[class*="st-key-card"]{background:#fff;border:1px solid #e1eae8;border-radius:16px;padding:18px 20px;box-shadow:0 1px 2px rgba(16,48,46,.04)}
[data-testid="stDataFrame"] .dvn-scroller,[data-testid="stDataFrameResizable"] .dvn-scroller{scrollbar-width:auto !important;scrollbar-color:#8fb9b1 #eef4f3 !important}
[data-testid="stDataFrame"] .dvn-scroller::-webkit-scrollbar{width:12px !important;height:14px !important;display:block !important}
[data-testid="stDataFrame"] .dvn-scroller::-webkit-scrollbar-corner{background:#eef4f3}
[data-testid="stDataFrame"] .dvn-scroller::-webkit-scrollbar-thumb{background:#8fb9b1;border-radius:6px;border:2px solid #eef4f3}
[data-testid="stDataFrame"] .dvn-scroller::-webkit-scrollbar-track{background:#eef4f3}
div[data-testid="stMetric"]{background:#f5f9f8;border:1px solid #e3ecea;border-radius:12px;padding:10px 14px}
.stApp .stButton button[kind="primary"]{background:#0f5e57;border-color:#0f5e57}
.stApp .stButton button[kind="primary"]:hover{background:#0c4c47}
.part .pn{font-size:22px;font-weight:800;color:#0c2b29;line-height:1.2}
.part .desc{font-size:15px;color:#46615e;margin:2px 0 8px}
.part .meta{font-size:14px;color:#46615e;margin-bottom:8px}
.part .flag{font-weight:700;margin-right:8px;padding:2px 10px;border-radius:999px;font-size:13px}
.part .flag.overpriced{background:#fde8e4;color:#b4321c}.part .flag.underpriced{background:#e4ecfd;color:#2448a8}
.part .flag.below{background:#fdf3d6;color:#8a6400}
.counter{text-align:center;color:#5d7a77;font-size:14px}
.sub{font-size:13px;font-weight:700;color:#46615e;text-transform:none;margin:0 0 6px}
.st-key-card_detail [data-testid="stMetric"]{padding:8px 12px}
.st-key-card_detail [data-testid="stMetricLabel"] p{font-size:13px;color:#5d7a77}
.st-key-card_detail [data-testid="stMetricValue"]{font-size:22px;font-weight:700;color:#0c2b29}
.st-key-card_detail [data-testid="stMetricDelta"]{font-size:12px}
.st-key-card_detail .why{font-size:14px;line-height:1.55;margin:0}
.st-key-decbox{background:#f7faf9;border:1px solid #e1eae8;border-radius:12px;padding:12px 14px}
.st-key-card_detail .chips{font-size:12px;color:#5d7a77}
.why{border-left:4px solid #14806c;padding:10px 14px;background:#ecf7f4;border-radius:8px;margin:6px 0 12px;color:#17403c}
.chips span{font-family:'JetBrains Mono',monospace;font-size:11px;margin-left:4px;font-weight:700;border:1px solid #9ad8c9;background:#e7f7f2;color:#0f5e57;border-radius:6px;padding:3px 9px;margin:0 6px 6px 0;display:inline-block}
.sec{font-size:17px;font-weight:800;margin:4px 0 10px;color:#0c2b29}
</style>""", unsafe_allow_html=True)


def msi(name: str) -> str:
    return f"<span class='msi'>{name}</span>"


def money(v) -> str:
    return "—" if v is None or pd.isna(v) else f"${v:,.2f}"

# --------------------------------------------------------------------------- tables
# Text columns are sized to their longest value so nothing is cut off; when the columns are wider than the
# page the table scrolls horizontally (scrollbars are always shown, see CSS).

def _fit_text_widths(data, column_config: dict | None) -> dict:
    cfg = dict(column_config or {})
    if not isinstance(data, pd.DataFrame) or data.empty:
        return cfg
    for col in data.columns:
        if not (pd.api.types.is_string_dtype(data[col]) or data[col].dtype == object):
            continue
        c = cfg.get(col)
        kind = (c or {}).get("type_config", {}).get("type") if isinstance(c, dict) else None
        if c is not None and not isinstance(c, (dict, str)):
            continue
        if kind not in (None, "text"):
            continue
        label = (c.get("label") if isinstance(c, dict) else None) or (c if isinstance(c, str) else str(col))
        longest = max(int(data[col].astype(str).str.len().max() or 0), len(str(label)))
        px_ = int(min(1200, max(90, longest * 7.6 + 32)))
        if isinstance(c, dict):
            cfg[col] = {**c, "width": px_}
        else:
            cfg[col] = st.column_config.TextColumn(label, width=px_)
    return cfg


def similar_table(tbl: pd.DataFrame, flags: dict) -> str:
    """Similar parts as a compact table: fixed font, wrapping text, every column visible.
    Only rows that are price anomalies are highlighted."""
    def num(v, fmt):
        return "—" if v is None or pd.isna(v) else fmt.format(v)
    head = ["Part no.", "Description", "Understood as", "Similarity", "Part-no. score", "Desc. score",
            "List price", "vs this part", "Cost", "CM %", "Last sold", "Weight (lb)"]
    rows = []
    for t in tbl.itertuples():
        me = t.role.startswith("▶")
        vs = "" if me else num(t.vs_this, "{:+.0f}%")
        vcls = "" if me or pd.isna(t.vs_this) else (" up" if t.vs_this > 0 else " dn")
        cells = [f"<td class='pn'>{esc(t.part_no)}</td>",
                 f"<td class='tx'>{esc(t.description)}</td>", f"<td class='tx mut'>{esc(t.desc_norm)}</td>",
                 f"<td class='sc'><b>{num(t.similarity, '{:.0f}%')}</b></td>", f"<td class='sc'>{num(t.pn_sim, '{:.0f}%')}</td>",
                 f"<td class='sc'>{num(t.desc_sim, '{:.0f}%')}</td>", f"<td class='nm'><b>{money(t.price)}</b></td>",
                 f"<td class='nm{vcls}'>{vs}</td>", f"<td class='nm'>{money(t.cost)}</td>",
                 f"<td class='nm'>{num(t.cm_pct, '{:.1f}%')}</td>", f"<td class='nm'>{money(t.last_sold)}</td>",
                 f"<td class='nm'>{num(t.weight_lb, '{:.3f}')}</td>"]
        flag = flags.get(t.part_no, "")
        tip = f" title='Price anomaly: {esc(flag)}'" if flag else ""
        rows.append(f"<tr class='{'anom' if flag else ''}'{tip}>{''.join(cells)}</tr>")
    return ("<div class='simtbl'><table><thead><tr>" + "".join(f"<th>{h}</th>" for h in head) +
            "</tr></thead><tbody>" + "".join(rows) + "</tbody></table></div>")


def show_df(data, **kw):
    kw["column_config"] = _fit_text_widths(data, kw.get("column_config"))
    return st.dataframe(data, **kw)



# --------------------------------------------------------------------------- storage

def stem_of(file_name: str) -> str:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return Path(file_name).stem


def audit_path(file_name: str) -> Path:
    return DATA_DIR / f"{stem_of(file_name)}_audit_trail.csv"


def settings_path(file_name: str) -> Path:
    return DATA_DIR / f"{stem_of(file_name)}_settings.json"


def load_audit(file_name: str) -> pd.DataFrame:
    p = audit_path(file_name)
    return pd.read_csv(p, dtype={"part_no": str}, keep_default_na=False) if p.exists() else pd.DataFrame(columns=AUDIT_COLS)


def append_audit(file_name: str, event: dict):
    p = audit_path(file_name)
    pd.DataFrame([event], columns=AUDIT_COLS).to_csv(p, mode="a", header=not p.exists(), index=False)


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def current_decisions(audit: pd.DataFrame) -> dict:
    dec = {}
    for r in audit.itertuples(index=False):
        if r.action == "Undo":
            dec.pop(r.part_no, None)
        elif r.action in ("Approve", "Reject", "Override"):
            dec[r.part_no] = {"decision": r.action, "final_price": float(r.final_price), "note": r.note,
                              "decided_at": r.timestamp, "analyst": r.analyst}
    return dec


def load_settings(file_name: str) -> dict:
    p = settings_path(file_name)
    s = json.loads(p.read_text()) if p.exists() else {}
    return {"min_cm": s.get("min_cm", 30.0), "max_inc": s.get("max_inc", 50.0), "excluded": s.get("excluded", [])}


def save_settings(file_name: str, s: dict):
    settings_path(file_name).write_text(json.dumps(s, indent=2))


# --------------------------------------------------------------------------- model

@st.cache_data(show_spinner="Reading price list…")
def load(data: bytes, name: str):
    raw = E.read_price_list(data, name)
    return E.prepare(raw, E.map_columns(raw.columns))


@st.cache_data(show_spinner="Learning part patterns and detecting price anomalies…")
def fit(df, min_cm: float, max_inc: float, excluded: tuple):
    return E.run_model(df, min_cm, max_inc, frozenset(excluded))


# --------------------------------------------------------------------------- state

ss = st.session_state
ss.setdefault("page", "load")
if ss.page not in {k for k, *_ in NAV}:
    ss.page = "load"
ss.setdefault("show_upload", False)


def go(page: str, **kw):
    ss.page = page
    for k, v in kw.items():
        ss[k] = v
    if "cur" in kw:
        ss.show_list = False


# --------------------------------------------------------------------------- sidebar

with st.sidebar:
    st.markdown("<div class='brand'><div class='logo'><span></span></div><div><b>PriceAlign</b>"
                "<small>Parts pricing · similarity &amp; anomalies</small></div></div>", unsafe_allow_html=True)
    nav_slot = st.container()
    st.divider()
    if "fname" in ss:
        st.markdown(f"<div class='side-label'>Price list</div><div class='filechip'>{msi('description')} {esc(ss.fname)}</div>",
                    unsafe_allow_html=True)
    st.markdown("<div class='side-label'>Analyst (recorded in audit trail)</div>", unsafe_allow_html=True)
    analyst = st.text_input("Analyst", value=getpass.getuser(), label_visibility="collapsed")


def take_upload(up):
    if up is not None and ss.get("upload_sig") != (up.name, up.size):
        ss.upload_sig = (up.name, up.size)
        ss.data, ss.fname = up.getvalue(), up.name
        ss.show_upload = False
        st.rerun()


# --------------------------------------------------------------------------- top bar

_, label_, _, step_, hint_ = next(n for n in NAV if n[0] == ss.page)
st.markdown(f"<p class='crumb'>{step_} · {hint_}</p><p class='ptitle'>{label_}</p>", unsafe_allow_html=True)

# --------------------------------------------------------------------------- data + model

STEP_ICONS = ["database", "hub", "task_alt", "table_view"]
PROGRESS = {"done": set(), "next": "load"}   # filled in once the price list is analysed


def render_nav():
    """Step menu in the sidebar: the next step is outlined and tagged NEXT, finished steps get a tick."""
    with nav_slot:
        for n, (key, label, icon, _, _) in enumerate(NAV, 1):
            tick = "  ✓" if key in PROGRESS["done"] and key != ss.page else ""
            box = st.container(key="navnext") if key == PROGRESS["next"] and key != ss.page else st.container()
            with box:
                if st.button(f"{n} · {label}{tick}", icon=icon, key=f"nav_{key}",
                             type="primary" if ss.page == key else "secondary"):
                    go(key)
                    st.rerun()


def steps_strip():
    cells = []
    for n, ((key, lab, _, _, h), ic) in enumerate(zip(NAV, STEP_ICONS), 1):
        cls = "next" if key == PROGRESS["next"] and key != ss.page else ("cur" if key == ss.page else "")
        cls += " done" if key in PROGRESS["done"] else ""
        mark = "✓" if key in PROGRESS["done"] else str(n)
        cells.append(f"<div class='{cls}'><span class='ic'>{msi(ic)}</span><span class='n'>{mark}</span>"
                     f"<b>{esc(lab)}</b><small>{esc(h)}</small></div>")
    st.markdown("<div class='steps'>" + "".join(cells) + "</div>", unsafe_allow_html=True)


def next_bar(title: str, sub: str, label: str = "", target: str = "", icon: str = ":material/arrow_forward:",
             download: tuple | None = None):
    """Highlighted call to action for the next thing to do."""
    with st.container(key="nextbar"):
        c1, c2 = st.columns([3, 1.3], vertical_alignment="center")
        c1.markdown(f"<div class='nb'><span class='msi'>bolt</span><div><small>NEXT STEP</small><b>{esc(title)}</b>"
                    f"<span class='sub'>{esc(sub)}</span></div></div>", unsafe_allow_html=True)
        if download:
            data, fname, mime = download
            c2.download_button(label, data, fname, mime, type="primary", icon=icon, width="stretch", key="nextbar_dl")
        elif c2.button(label, type="primary", icon=icon, width="stretch", key="nextbar_btn"):
            go(target)
            st.rerun()


def landing():
    """First run: no price list loaded yet, so show only the steps and how to start."""
    with st.container(key="hero"):
        st.markdown(
            "<span class='pill'><i></i>Ready when you are</span>"
            "<h1>Start by loading your <em>price list.</em></h1>"
            "<p class='lead'>Upload a price list with part number, description and price (cost, last sold price and "
            "weight help too). Parts whose numbers differ only in the last "
            f"{E.TRAILING_CHARS} characters and whose descriptions mean the same thing are matched, prices out of line "
            "are flagged, and you approve, reject or override each suggested price.</p>", unsafe_allow_html=True)
        with st.container(key="uploadbox"):
            st.markdown(f"<div class='uphead'>{msi('upload_file')}<div><b>Upload your price list</b>"
                        "<small>Drag a file into the box or click Upload · CSV, TSV or Excel</small></div></div>",
                        unsafe_allow_html=True)
            take_upload(st.file_uploader("Upload price list", type=["csv", "tsv", "txt", "xlsx", "xls"], key="hero_up",
                                         label_visibility="collapsed"))
        steps_strip()


if "data" not in ss:
    render_nav()
    if ss.page != "load":
        st.info("Load a price list first (step 1).", icon=":material/info:")
        if st.button("Go to step 1 · Load price list", type="primary"):
            go("load"); st.rerun()
    else:
        landing()
    st.stop()
file_name = ss.fname
try:
    df = load(ss.data, file_name)
except Exception as e:  # noqa: BLE001
    st.error(f"Could not read {file_name}: {e}")
    st.stop()

if ss.get("file") != file_name:
    ss.file, ss.cur, ss.last_sel, ss.ver = file_name, None, None, 0
    ss.cfg = load_settings(file_name)
cfg = ss.cfg
res, m, issues, L = fit(df, cfg["min_cm"], cfg["max_inc"], tuple(sorted(cfg["excluded"])))
audit = load_audit(file_name)
dec = current_decisions(audit)
flagged = res[res["flag"] != ""].sort_values("priority", ascending=False).copy()
flagged["status"] = flagged["part_no"].map(lambda p: dec.get(p, {}).get("decision", "Pending"))
pending = flagged[flagged["status"] == "Pending"]
done = len(flagged) - len(pending)


@st.cache_data(show_spinner=False)
def build_families(res: pd.DataFrame, m: pd.DataFrame):
    parent = {}

    def root(x):
        while parent.get(x, x) != x:
            parent[x] = parent.get(parent[x], parent[x])
            x = parent[x]
        return x

    for a, b in zip(m["a"], m["b"]):
        parent[root(a)] = root(b)
    fam_of = {i: root(i) for i in set(m["a"]) | set(m["b"])}
    rows = []
    groups = pd.Series(fam_of).groupby(lambda i: fam_of[i]).groups
    for fid, idx in groups.items():
        g = res.loc[list(idx)]
        pr = g["price"][g["price"] > 0]
        rows.append({"family": fid, "Family": os.path.commonprefix(list(g["part_no"].str.upper())) + "··",
                     "Parts": len(g), "Typical description": g["desc_norm"].mode().iat[0] if len(g) else "",
                     "Lowest price": pr.min(), "Highest price": pr.max(),
                     "Price spread": pr.max() / pr.min() if len(pr) > 1 else 1.0,
                     "Anomalies": int((g["flag"] != "").sum())})
    fam = pd.DataFrame(rows).sort_values(["Anomalies", "Price spread"], ascending=False).reset_index(drop=True)
    return fam, fam_of


families, fam_of = build_families(res, m)

if ss.page == "match":
    ss.visited_match = True
PROGRESS["done"] = {"load"} | ({"match"} if ss.get("visited_match") else set()) | \
    ({"review"} if len(flagged) and not len(pending) else set())
PROGRESS["next"] = {"load": "match", "match": "review" if len(pending) else "audit"}.get(
    ss.page, "review" if len(pending) else "audit")
render_nav()


# =========================================================================== step 1: load price list

def page_load():
    matched = len(set(m["a"]) | set(m["b"]))
    with st.container(key="hero"):
        st.markdown(
            f"<span class='pill'><i></i>Loaded: {esc(file_name)} · {len(df):,} parts</span>"
            f"<h1>{len(flagged):,} parts are priced out of line with their <em>matches.</em></h1>"
            "<p class='lead'>Parts match when their part numbers are identical except the last "
            f"{E.TRAILING_CHARS} characters and their descriptions mean the same thing (BRK, BRAK and BRAKE are read alike). "
            "Each anomaly gets a suggested price for you to approve, reject or override.</p>", unsafe_allow_html=True)
        b1, b2, b3, _ = st.columns([1.6, 1.4, 1.1, 1.5], vertical_alignment="center")
        with b1.container(key="glowbtn"):
            if st.button("Next: match similar parts", type="primary", icon=":material/arrow_forward:", width="stretch"):
                go("match"); st.rerun()
        if b2.button("Upload another price list", icon=":material/cloud_upload:", width="stretch"):
            ss.show_upload = not ss.show_upload; st.rerun()
        if file_name != SAMPLE.name and SAMPLE.exists() and b3.button("Load sample", icon=":material/star:", width="stretch"):
            ss.data, ss.fname = SAMPLE.read_bytes(), SAMPLE.name; st.rerun()
        if ss.show_upload:
            with st.container(key="uploadbox"):
                st.markdown(f"<div class='uphead'>{msi('upload_file')}<div><b>Upload another price list</b>"
                                "<small>Drag a file into the box or click Upload · CSV, TSV or Excel</small></div></div>",
                                unsafe_allow_html=True)
                take_upload(st.file_uploader("Upload another price list", type=["csv", "tsv", "txt", "xlsx", "xls"],
                                             key="hero_up", label_visibility="collapsed"))
        steps_strip()

    st.markdown(f"""
<div class='kpis'>
 <div class='kpi'><div class='h'>{msi('database')} Parts loaded</div><b>{len(df):,}</b><small>{esc(file_name)}</small></div>
 <div class='kpi'><div class='h'>{msi('hub')} Parts with similar parts</div><b>{matched:,}</b><small>{len(families):,} part-number families</small></div>
 <div class='kpi'><div class='h'>{msi('task_alt')} Anomalies to review</div><b>{len(pending):,}</b><small>{done:,} of {len(flagged):,} decided</small></div>
 <div class='kpi'><div class='h'>{msi('table_view')} Audit entries</div><b>{len(audit):,}</b><small>decisions and changes logged</small></div>
</div>""", unsafe_allow_html=True)


# =========================================================================== step 2: match similar parts

def similarity_order(key: str) -> bool:
    """Sort switch shown above every similar-parts table. Returns True for ascending."""
    choice = st.segmented_control("Sort by similarity", ["Highest first", "Lowest first"], default="Highest first",
                                  key=key, label_visibility="collapsed")
    return choice == "Lowest first"


def page_match():
    if len(pending):
        next_bar(f"Review {len(pending):,} price anomalies", "Approve, reject or override each suggested price, one part at a time.",
                 "Go to step 3", "review")
    else:
        next_bar("All anomalies are reviewed", "Download the updated price list and audit trail.", "Go to step 4", "audit")
    families_view()
    lone_parts_view()


def families_view():
    with st.container(key="card_fam"):
        q = st.text_input("Search", placeholder="Search a part number or description, e.g. brk shoe asm",
                          label_visibility="collapsed", key="match_q")
        fam = families
        if q.strip():
            qn = E.normalize_description(q, L["vmap"])
            key = re.sub(r"[^A-Z0-9]", "", q.upper())
            words = qn.split()
            hit_parts = res.index[res["part_no"].str.upper().str.replace(r"[^A-Z0-9]", "", regex=True).str.contains(key, regex=False)
                                  | res["desc_norm"].map(lambda d: all(w in d.split() for w in words) if words else False)]
            fam = fam[fam["family"].isin(set(fam_of.get(i) for i in hit_parts))]
            st.markdown("<div class='chips'>Read as " + "".join(f"<span>{esc(w)}</span>" for w in words) + "</div>",
                        unsafe_allow_html=True)
        st.markdown(f"<div class='sec'>Part-number families ({len(fam):,})</div>", unsafe_allow_html=True)
        ev = show_df(fam.drop(columns=["family"]), hide_index=True, width="stretch", height=420, row_height=40,
                     on_select="rerun", selection_mode="single-row", key=f"fam_{q}",
                     column_config={"Lowest price": st.column_config.NumberColumn(format="$%.2f"),
                                    "Highest price": st.column_config.NumberColumn(format="$%.2f"),
                                    "Price spread": st.column_config.NumberColumn(format="%.1f×")})
        st.caption("A family is a set of parts whose part numbers are identical except the last "
                   f"{E.TRAILING_CHARS} characters. Select one to see its parts.")
        rows = ev.selection.rows if ev and ev.selection else []
    if not rows:
        return
    fid = fam.iloc[rows[0]]["family"]
    members = res.loc[[i for i, f in fam_of.items() if f == fid]].sort_values("price")
    members["Status"] = [STATUS_ICON[dec[p]["decision"]] if p in dec else (FLAG_ICON[f] if f else "In line")
                         for p, f in zip(members["part_no"], members["flag"])]
    with st.container(key="card_members"):
        st.markdown(f"<div class='sec'>Parts in family {esc(fam.iloc[rows[0]]['Family'])}</div>", unsafe_allow_html=True)
        tbl = members[["part_no", "description", "desc_norm", "price", "cost", "cm_pct", "recommended", "Status"]].rename(columns={
            "part_no": "Part no.", "description": "Description", "desc_norm": "Understood as", "price": "List price",
            "cost": "Cost", "cm_pct": "CM %", "recommended": "Suggested"}).reset_index(drop=True)
        ev2 = show_df(tbl, hide_index=True, width="stretch", height=min(460, 40 * len(tbl) + 40), row_height=40,
                      on_select="rerun", selection_mode="single-row", key=f"mem_{fid}",
                      column_config={"List price": st.column_config.NumberColumn(format="$%.2f"),
                                     "Cost": st.column_config.NumberColumn(format="$%.2f"),
                                     "Suggested": st.column_config.NumberColumn(format="$%.2f"),
                                     "CM %": st.column_config.NumberColumn(format="%.1f%%")})
        r2 = ev2.selection.rows if ev2 and ev2.selection else []
        if r2 and tbl.at[r2[0], "Part no."] in set(pending["part_no"]):
            pn = tbl.at[r2[0], "Part no."]
            if st.button(f"Review {pn}", type="primary", icon=":material/arrow_forward:"):
                go("review", cur=pn); ss.ver += 1; st.rerun()
        else:
            st.caption("Select a flagged part to review it.")


def lone_parts_view():
    """Parts that no other part-number matches: why, and what was still checked (margin floor only)."""
    in_family = set(fam_of)
    lone = res.loc[~res.index.isin(in_family)].copy()
    short = df.loc[lone.index, "pn_key"].str.len() < E.MIN_PREFIX + E.TRAILING_CHARS
    lone["Why no similar parts"] = np.where(short, "Part number too short to compare", "Unique part number")
    lone["Status"] = [STATUS_ICON[dec[p]["decision"]] if p in dec else (FLAG_ICON[f] if f else "Margin OK")
                      for p, f in zip(lone["part_no"], lone["flag"])]
    n_short, n_below = int(short.sum()), int((lone["flag"] != "").sum())
    n_unique = len(lone) - n_short
    with st.container(key="card_lone"):
        st.markdown(f"<div class='sec'>Parts without similar parts ({len(lone):,})</div>", unsafe_allow_html=True)
        st.markdown(f"""<div class='kpis lone'>
 <div class='kpi'><div class='h'>{msi('fingerprint')} Unique part number</div><b>{n_unique:,}</b>
   <small>No other part shares the number apart from the last {E.TRAILING_CHARS} characters</small></div>
 <div class='kpi'><div class='h'>{msi('short_text')} Too short to compare</div><b>{n_short:,}</b>
   <small>Fewer than {E.MIN_PREFIX + E.TRAILING_CHARS} characters: needs {E.MIN_PREFIX} shared + {E.TRAILING_CHARS} that may differ</small></div>
 <div class='kpi'><div class='h'>{msi('warning')} Below margin floor</div><b>{n_below:,}</b>
   <small>Only check possible: margin under {cfg['min_cm']:.0f}% · reviewed in step 3</small></div>
 <div class='kpi'><div class='h'>{msi('check_circle')} Margin OK</div><b>{len(lone) - n_below:,}</b>
   <small>No sibling price to compare, margin at or above the floor</small></div>
</div>""", unsafe_allow_html=True)
        f1, f2 = st.columns([2.2, 1.6], vertical_alignment="center")
        q = f1.text_input("Search", placeholder="Search part number or description", label_visibility="collapsed", key="lone_q")
        show = f2.segmented_control("Show", ["All", "Unique", "Too short", "Below margin"], default="All",
                                    key="lone_f", label_visibility="collapsed") or "All"
        view = lone
        if show == "Unique":
            view = view[~short.loc[view.index]]
        elif show == "Too short":
            view = view[short.loc[view.index]]
        elif show == "Below margin":
            view = view[view["flag"] != ""]
        if q.strip():
            view = view[view["part_no"].str.contains(q.strip(), case=False, regex=False)
                        | view["description"].str.contains(q.strip(), case=False, regex=False)]
        view = view.sort_values(["flag", "cm_pct"], ascending=[False, True])
        tbl = view[["part_no", "description", "Why no similar parts", "price", "cost", "cm_pct", "last_sold", "Status"]].rename(
            columns={"part_no": "Part no.", "description": "Description", "price": "List price", "cost": "Cost",
                     "cm_pct": "CM %", "last_sold": "Last sold"}).reset_index(drop=True)
        ev = show_df(tbl, hide_index=True, width="stretch", height=min(420, 40 * max(len(tbl), 1) + 40), row_height=40,
                     on_select="rerun", selection_mode="single-row", key=f"lone_{show}_{q}",
                     column_config={"List price": st.column_config.NumberColumn(format="$%.2f"),
                                    "Cost": st.column_config.NumberColumn(format="$%.2f"),
                                    "Last sold": st.column_config.NumberColumn(format="$%.2f"),
                                    "CM %": st.column_config.NumberColumn(format="%.1f%%")})
        st.caption(f"Showing {len(tbl):,} of {len(lone):,} · lowest margin first. These parts have no sibling price to compare "
                   "with, so only the margin floor applies.")
        rows = ev.selection.rows if ev and ev.selection else []
        if rows and tbl.at[rows[0], "Part no."] in set(pending["part_no"]):
            pn = tbl.at[rows[0], "Part no."]
            if st.button(f"Review {pn}", type="primary", icon=":material/arrow_forward:", key="lone_review"):
                go("review", cur=pn); ss.ver += 1; st.rerun()


# =========================================================================== step 3: approve · reject · override

def pricing_policy():
    """Business rules used for every suggested price; changes re-run the analysis and are logged."""
    with st.expander(f"Pricing policy · margin floor {cfg['min_cm']:.0f}% · largest single increase {cfg['max_inc']:.0f}%",
                     icon=":material/tune:"):
        p1, p2, p3 = st.columns([1, 1, 1], vertical_alignment="bottom")
        mc = p1.number_input("Minimum margin floor (CM %)", 0.0, 90.0, float(cfg["min_cm"]), step=1.0, key="pol_cm",
                             help="Suggested prices never go below cost ÷ (1 − floor)")
        mi = p2.number_input("Largest single price increase (%)", 5.0, 500.0, float(cfg["max_inc"]), step=5.0, key="pol_inc",
                             help="Underpriced parts are raised by at most this much in one step")
        changed = (mc, mi) != (cfg["min_cm"], cfg["max_inc"])
        if p3.button("Save and re-price", type="primary", icon=":material/refresh:", disabled=not changed, width="stretch"):
            append_audit(file_name, dict(timestamp=now(), analyst=analyst, part_no="", description="", issue="Pricing policy",
                                         action="Policy changed", list_price="", suggested_price="", final_price="",
                                         note=f"Margin floor {cfg['min_cm']:.0f}% → {mc:.0f}%; "
                                              f"largest increase {cfg['max_inc']:.0f}% → {mi:.0f}%", model_reason=""))
            cfg["min_cm"], cfg["max_inc"] = mc, mi
            save_settings(file_name, cfg)
            st.rerun()
        st.caption("Applies to suggested prices of all anomalies still to review. Decisions already made keep their price.")


def page_review():
    PER = 10
    pricing_policy()
    # ---- filters and current list (pending anomalies only)
    f1, f2 = st.columns([3, 1])
    q = f1.text_input("Search", placeholder="Search part number or description", label_visibility="collapsed", key="an_q")
    flag_f = f2.selectbox("Flag", ["All flags", "Overpriced", "Underpriced", "Below margin floor"],
                          label_visibility="collapsed", key="an_flag")
    lst = pending
    if flag_f != "All flags":
        lst = lst[lst["flag"] == flag_f]
    if q:
        lst = lst[lst["part_no"].str.contains(q, case=False, regex=False) | lst["description"].str.contains(q, case=False, regex=False)]
    lst = lst.reset_index(drop=True)
    order = list(lst["part_no"])
    pages = max(1, -(-len(order) // PER))
    ss.setdefault("apage", 0)
    ss.setdefault("show_list", False)          # False: one part at a time; True: the anomaly list
    if (q, flag_f) != ss.get("an_filters"):
        if "an_filters" in ss:                 # a new search or filter: show what matches
            ss.show_list = True
        ss.an_filters, ss.apage = (q, flag_f), 0
    ss.apage = min(ss.apage, pages - 1)
    if ss.cur not in order:
        ss.cur = order[ss.apage * PER] if order else None
    if ss.cur in order and not ss.show_list:
        ss.apage = order.index(ss.cur) // PER

    def select(part):
        ss.cur, ss.ver, ss.show_list = part, ss.ver + 1, False
        if part in order:
            ss.apage = order.index(part) // PER

    # ---- selected part (above the table)
    detail = st.container(key="card_detail") if (not ss.show_list or ss.cur is None) else None
    if detail is not None:
      with detail:
        if ss.cur is None:
            if len(pending):
                st.success("No anomalies match these filters. Clear the search or flag filter to see the rest.")
            else:
                next_bar("Every anomaly has a decision", "Download the updated price list and the audit trail.",
                         "Go to step 4", "audit")
        else:
            r = res[res["part_no"] == ss.cur].iloc[0]
            i = int(r.name)
            pos = order.index(r.part_no)

            # row 1: identity + navigation
            h1, h0, h2, h3, h4 = st.columns([5.4, 1.5, 1.1, 1.2, 1.1], vertical_alignment="center")
            if h0.button(f"All anomalies ({len(order):,})", icon=":material/list:", width="stretch", key="show_all"):
                ss.show_list, ss.ver = True, ss.ver + 1; st.rerun()
            chips = "".join(f"<span>{esc(w)}</span>" for w in r.desc_norm.split()) if r.desc_norm else ""
            h1.markdown(
                f"<div class='part'><div class='pn'>{esc(r.part_no)}</div><div class='desc'>{esc(r.description)}</div>"
                f"<div class='meta'><span class='flag {r.flag.split()[0].lower()}'>{esc(FLAG_ICON[r.flag])}</span>"
                f"{esc(r.confidence)} confidence · {r.peer_count} similar parts"
                + (f" · anomaly score <b>{r.anomaly_score:.0f}</b>/100" if pd.notna(r.anomaly_score) else "")
                + f"</div><div class='chips'>Read as {chips}</div></div>", unsafe_allow_html=True)
            if h2.button("Previous", icon=":material/chevron_left:", disabled=pos <= 0, width="stretch", key="prev_part"):
                select(order[pos - 1]); st.rerun()
            h3.markdown(f"<div class='counter'>Anomaly <b>{pos + 1}</b> of {len(order):,}</div>", unsafe_allow_html=True)
            if h4.button("Next", icon=":material/chevron_right:", disabled=pos >= len(order) - 1, width="stretch", key="next_part"):
                select(order[pos + 1]); st.rerun()

            # row 2: price figures
            new_cm = 100 * (r.recommended - r.cost) / r.recommended if r.cost > 0 else None
            c = st.columns(6)
            c[0].metric("List price", money(r.price))
            c[1].metric("Similar parts' price", money(r.reference), help="Similarity-weighted median, adjusted for weight")
            c[2].metric("Suggested price", money(r.recommended), f"{r.change:+,.2f}")
            c[3].metric("Margin now", f"{r.cm_pct:.1f}%" if pd.notna(r.cm_pct) else "—")
            c[4].metric("Margin at suggested", f"{new_cm:.1f}%" if new_cm is not None else "—")
            c[5].metric("Cost", money(r.cost) if r.cost > 0 else "—",
                        f"last sold {money(r.last_sold)}" if pd.notna(r.last_sold) else None, delta_color="off")

            # row 3: reasoning + decision
            st.markdown("<div class='sub'>Why it was flagged</div>", unsafe_allow_html=True)
            st.markdown(f"<div class='why'>{esc(r.explanation)}</div>", unsafe_allow_html=True)
            with st.container(key="decbox"):
                st.markdown("<div class='decnext'>⚡ NEXT ACTION · decide on this part</div>", unsafe_allow_html=True)

                def decide(action: str, price: float):
                    append_audit(file_name, dict(timestamp=now(), analyst=analyst, part_no=r.part_no, description=r.description,
                                                 issue=r.flag, action=action, list_price=r.price, suggested_price=r.recommended,
                                                 final_price=round(float(price), 2), note=ss.get(f"note_{r.part_no}", ""),
                                                 model_reason=r.explanation))
                    rest = [p for p in order if p != r.part_no]
                    ss.cur = rest[min(pos, len(rest) - 1)] if rest else None
                    ss.apage, ss.ver = (min(pos, len(rest) - 1) // PER if rest else 0), ss.ver + 1
                    st.rerun()

                b1, b2, o1, o2 = st.columns([1.25, 1.25, 1, 0.8], vertical_alignment="bottom")
                if b1.button(f"Approve {money(r.recommended)}", icon=":material/check_circle:", type="primary", width="stretch"):
                    decide("Approve", r.recommended)
                if b2.button(f"Reject · keep {money(r.price)}", icon=":material/cancel:", width="stretch"):
                    decide("Reject", r.price)
                ov = o1.number_input("Override price ($)", min_value=0.0, step=1.0, format="%.2f",
                                     value=float(r.recommended), key=f"ov_{r.part_no}")
                if o2.button("Override", icon=":material/edit:", width="stretch"):
                    if ov > 0:
                        decide("Override", ov)
                    else:
                        st.warning("Enter an override price above zero.")
                n1, n2 = st.columns([2.5, 1.8], vertical_alignment="bottom")
                n1.text_input("Note (optional)", key=f"note_{r.part_no}", placeholder="Reason for your decision")
                if ov > 0 and r.cost > 0:
                    n2.caption(f"Margin at override price: {100 * (ov - r.cost) / ov:.1f}%")

            # row 4: one similar-parts table (this part first)
            mm = m[(m["a"] == i) | (m["b"] == i)]
            js = np.where(mm["a"] == i, mm["b"], mm["a"])
            sim = res.loc[js, ["part_no", "description", "desc_norm", "price", "cost", "cm_pct", "last_sold", "weight_lb"]].reset_index(drop=True)
            sim["desc_sim"] = mm["desc_sim"].values
            sim["pn_sim"] = mm["pn_sim"].values
            sim["similarity"] = mm["match_score"].values
            sim["role"] = np.where(sim["desc_sim"] >= L["peer_threshold"], "Similar · used for price", "Same prefix · different part")
            hd, srt = st.columns([4, 1.4], vertical_alignment="center")
            with srt:
                asc = similarity_order(f"sort_rev_{r.part_no}")
            sim = sim.sort_values(["similarity", "price"], ascending=[asc, True])
            me = res.loc[[i], ["part_no", "description", "desc_norm", "price", "cost", "cm_pct", "last_sold", "weight_lb"]].assign(
                desc_sim=100.0, pn_sim=100.0, similarity=100.0, role="▶ This part")
            tbl = pd.concat([me, sim], ignore_index=True)
            tbl["vs_this"] = (100 * (tbl["price"] / r.price - 1)).round(0)
            n_used = int((sim["role"] == "Similar · used for price").sum())
            hd.markdown(f"<div class='sub' style='margin-top:6px'>Similar parts · {len(sim)} share the part-number prefix "
                        f"<code>{esc(r.part_no[:-E.TRAILING_CHARS])}··</code>, {n_used} used for the price check</div>",
                        unsafe_allow_html=True)
            st.markdown(similar_table(tbl, dict(zip(res['part_no'], res['flag']))), unsafe_allow_html=True)
            if sim.empty:
                st.caption("No other part numbers share this prefix: the flag is based on margin only.")

    # ---- anomaly table: 10 per page
    if ss.show_list and order:
      with st.container(key="card_list"):
        st.markdown(f"<div class='sec'>Anomalies to review ({len(order):,}) · select a row to review it</div>",
                    unsafe_allow_html=True)
        page_rows = lst.iloc[ss.apage * PER:(ss.apage + 1) * PER].reset_index(drop=True)
        table = pd.DataFrame({"Part no.": page_rows["part_no"], "Description": page_rows["description"],
                              "Issue": page_rows["flag"].map(FLAG_ICON), "Confidence": page_rows["confidence"],
                              "List price": page_rows["price"], "Similar parts' price": page_rows["reference"],
                              "Suggested": page_rows["recommended"], "Anomaly score": page_rows["anomaly_score"]})
        event = show_df(table, hide_index=True, width="stretch", height=48 * max(len(table), 1) + 40, row_height=48,
                             on_select="rerun", selection_mode="single-row", key=f"list_{ss.ver}_{ss.apage}_{flag_f}_{q}",
                             column_config={"List price": st.column_config.NumberColumn(format="$%.2f"),
                                            "Similar parts' price": st.column_config.NumberColumn(format="$%.2f"),
                                            "Suggested": st.column_config.NumberColumn(format="$%.2f"),
                                            "Anomaly score": st.column_config.NumberColumn(format="%.0f", width=110),
                                            "Description": st.column_config.TextColumn(width="large")})
        rows = event.selection.rows if event and event.selection else []
        if rows and rows[0] < len(page_rows):
            select(page_rows.at[rows[0], "part_no"]); st.rerun()
        p1, p2, p3, p4, p5 = st.columns([1, 1, 2, 1, 1], vertical_alignment="center")
        if p1.button("First", icon=":material/first_page:", disabled=ss.apage == 0, width="stretch"):
            ss.apage, ss.ver = 0, ss.ver + 1; st.rerun()
        if p2.button("Previous page", icon=":material/chevron_left:", disabled=ss.apage == 0, width="stretch"):
            ss.apage, ss.ver = ss.apage - 1, ss.ver + 1; st.rerun()
        p3.markdown(f"<div style='text-align:center;color:#5d7a77'>Page {ss.apage + 1} of {pages} · "
                    f"rows {ss.apage * PER + 1 if order else 0}–{min(len(order), (ss.apage + 1) * PER)} of {len(order):,}</div>",
                    unsafe_allow_html=True)
        if p4.button("Next page", icon=":material/chevron_right:", disabled=ss.apage >= pages - 1, width="stretch"):
            ss.apage, ss.ver = ss.apage + 1, ss.ver + 1; st.rerun()
        if p5.button("Last", icon=":material/last_page:", disabled=ss.apage >= pages - 1, width="stretch"):
            ss.apage, ss.ver = pages - 1, ss.ver + 1; st.rerun()

    # ---- progress (bottom)
    st.progress(done / max(1, len(flagged)), text=f"{done:,} of {len(flagged):,} anomalies reviewed · "
                                                   f"decided parts move to the Audit trail")


# =========================================================================== step 4: audit & export

def updated_prices() -> pd.DataFrame:
    full = res.drop(columns=["priority", "log_ratio", "peer_z"]).copy()
    full["decision"] = full["part_no"].map(lambda p: dec.get(p, {}).get("decision", ""))
    full["final_price"] = [dec[p]["final_price"] if p in dec else pr for p, pr in zip(full["part_no"], full["price"])]
    full["decided_by"] = full["part_no"].map(lambda p: dec.get(p, {}).get("analyst", ""))
    return full


def page_audit():
    if len(pending):
        next_bar(f"{len(pending):,} anomalies still need a decision", "Finish the review before exporting final prices.",
                 "Back to step 3", "review", icon=":material/arrow_back:")
    else:
        next_bar("Download the updated price list", "Every anomaly has a decision; final prices are ready.",
                 "Download updated prices", icon=":material/download:",
                 download=(updated_prices().to_csv(index=False).encode(), f"{stem_of(file_name)}_updated_prices.csv", "text/csv"))
    decided = pd.DataFrame([{"part_no": k, **v} for k, v in dec.items()])
    base = res.set_index("part_no")["price"]
    delta = sum(v["final_price"] - base.get(k, v["final_price"]) for k, v in dec.items())
    cnt = lambda k: int((decided["decision"] == k).sum()) if len(decided) else 0  # noqa: E731
    st.markdown(f"""
<div class='kpis' style='margin-top:0'>
 <div class='kpi'><div class='h'>{msi('check_circle')} Approved</div><b>{cnt('Approve'):,}</b><small>suggested price accepted</small></div>
 <div class='kpi'><div class='h'>{msi('edit')} Overridden</div><b>{cnt('Override'):,}</b><small>analyst set the price</small></div>
 <div class='kpi'><div class='h'>{msi('cancel')} Rejected</div><b>{cnt('Reject'):,}</b><small>current price kept</small></div>
 <div class='kpi'><div class='h'>{msi('payments')} Net list price change</div><b>${delta:,.0f}</b><small>{len(audit):,} events logged</small></div>
</div>""", unsafe_allow_html=True)

    with st.container(key="card_log"):
        f1, f2, f3 = st.columns([2, 1, 1])
        q = f1.text_input("Search part number, note or description")
        acts = f2.multiselect("Action", sorted(audit["action"].unique()) if len(audit) else [])
        who = f3.multiselect("Analyst", sorted(audit["analyst"].unique()) if len(audit) else [])
        view = audit.iloc[::-1]
        if q:
            view = view[view[["part_no", "note", "description"]].astype(str).apply(lambda s: s.str.contains(q, case=False, regex=False)).any(axis=1)]
        if acts:
            view = view[view["action"].isin(acts)]
        if who:
            view = view[view["analyst"].isin(who)]
        show_df(view, hide_index=True, width="stretch", height=480, row_height=64,
                     column_config={"model_reason": st.column_config.TextColumn("Model reason", width="large"),
                                    "description": st.column_config.TextColumn("Description", width="medium"),
                                    "note": st.column_config.TextColumn("Note", width="medium"),
                                    "list_price": st.column_config.NumberColumn("List price", format="$%.2f"),
                                    "suggested_price": st.column_config.NumberColumn("Suggested", format="$%.2f"),
                                    "final_price": st.column_config.NumberColumn("Final price", format="$%.2f")})
        st.caption(f"Every decision and model change, newest first. Stored in {audit_path(file_name)}.")

    g1, g2 = st.columns(2, gap="medium")
    with g1.container(key="card_change"):
        st.markdown("<div class='sec'>Change a decision</div>", unsafe_allow_html=True)
        if not dec:
            st.caption("No decisions yet.")
        else:
            pick = st.selectbox("Decided part", sorted(dec), label_visibility="collapsed",
                                format_func=lambda p: f"{p} · {STATUS_ICON[dec[p]['decision']]} at {money(dec[p]['final_price'])} by {dec[p]['analyst']}")
            if st.button("Send back for review", icon=":material/undo:"):
                rr = res[res["part_no"] == pick].iloc[0]
                append_audit(file_name, dict(timestamp=now(), analyst=analyst, part_no=pick, description=rr.description,
                                             issue=rr.flag, action="Undo", list_price=rr.price, suggested_price=rr.recommended,
                                             final_price="", model_reason="",
                                             note=f"Reopened; previous decision {dec[pick]['decision']} at {money(dec[pick]['final_price'])}"))
                ss.cur, ss.ver = pick, ss.ver + 1
                st.rerun()
    with g2.container(key="card_export"):
        st.markdown("<div class='sec'>Export</div>", unsafe_allow_html=True)
        full = updated_prices()
        stem = stem_of(file_name)
        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine="openpyxl") as xw:
            full.to_excel(xw, sheet_name="Updated prices", index=False)
            full[full["flag"] != ""].to_excel(xw, sheet_name="Price anomalies", index=False)
            audit.to_excel(xw, sheet_name="Audit trail", index=False)
            L["variants"].to_excel(xw, sheet_name="Description variants", index=False)
            issues.to_excel(xw, sheet_name="Master data checks", index=False)
        e1, e2, e3 = st.columns(3)
        e1.download_button("Audit trail", audit.to_csv(index=False).encode(), f"{stem}_audit_trail.csv", "text/csv",
                           width="stretch", disabled=audit.empty, icon=":material/download:")
        e2.download_button("Updated prices", full.to_csv(index=False).encode(), f"{stem}_updated_prices.csv", "text/csv",
                           width="stretch", icon=":material/download:")
        e3.download_button("Full analysis", buf.getvalue(), f"{stem}_price_analysis.xlsx",
                           "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", width="stretch",
                           icon=":material/download:")


{"load": page_load, "match": page_match, "review": page_review, "audit": page_audit}[ss.page]()
