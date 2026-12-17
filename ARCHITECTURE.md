# Architecture

How PriceAlign is built: the components, the model pipeline, and how data moves through the app.

## Overview

PriceAlign is a single-process Python application with two modules:

| Module | Role |
|---|---|
| [`pricing_app/engine.py`](pricing_app/engine.py) | Pure Python and pandas. Reads the price list, learns the matching rules, scores similar parts, detects price anomalies and suggests prices. It has no user-interface code and can be used on its own. |
| [`pricing_app/app.py`](pricing_app/app.py) | Streamlit user interface. Calls the engine, holds session state, and stores analyst decisions and settings as files. |

```
             ┌──────────────────────────── app.py (Streamlit) ─────────────────────────────┐
 Browser ◄──►│  Step 1 Load   Step 2 Match    Step 3 Approve·reject·override   Step 4 Audit │
             │      │              ▲                    │          ▲                 │      │
             │      ▼              │                    ▼          │                 ▼      │
             │  read & map ──► fit() (cached) ──► results ──► decisions ◄── audit trail CSV │
             └──────┬───────────────┬──────────────────────────────┬────────────────────────┘
                    ▼               ▼                              ▼
             engine.read_price_list  engine.run_model         decisions/ folder
             engine.map_columns      (learn → match →         <file>_audit_trail.csv
             engine.prepare           score → flag →          <file>_settings.json
                                      recommend)
```

There is no database and no external service. All processing happens in memory on the machine running the app, and the analysis of 7,009 parts takes about 1.5 seconds.

## Model pipeline (`engine.run_model`)

Every threshold except three business rules (`TRAILING_CHARS`, `MIN_PREFIX` and `MIN_PEERS`) is learned again from each uploaded price list.

### 1. Load and prepare

- `read_price_list` reads CSV, TSV or Excel. For text files the separator is detected from the header line.
- `map_columns` maps headers to fields (part number, description, price, cost, margin, last sold, weight, unit) using keyword hints.
- `prepare` converts numbers (removing `$` and `,`), converts weights to pounds, and builds `pn_key`: the part number upper-cased with only letters and digits kept.

### 2. Part-number matching (`part_number_pairs`)

Two parts are candidates when their `pn_key`s are identical except for the last `TRAILING_CHARS` (2) characters, and the shared part is at least `MIN_PREFIX` (5) characters long. Parts are bucketed by prefix, so this is close to linear in the number of parts rather than comparing every pair.

On the sample this gives 6,972 pairs. Connected pairs are grouped into 944 **part-number families** with union-find (`build_families` in `app.py`).

### 3. Description variants (`learn_variants`)

These rules teach the model that words such as BRK, BRAK and BRAKE mean the same thing:

1. A seed dictionary (`DOMAIN_DICT`) of common parts-catalogue abbreviations.
2. Candidate variants are found by pattern: vowel-free abbreviations, truncations, and spelling slips one edit away (Indel distance 1).
3. A candidate is accepted only with evidence from the data. Either it appears in a sibling part whose number differs only in the last characters (**sibling evidence**), or it appears next to the same neighbouring words as the full word (**context evidence**). Patterns that are safe on their own, such as long misspellings, long truncations and vowel-free abbreviations of 4+ letters, need no extra evidence.

`normalize_description` then rewrites every description with the learned map. The sample yields 191 variants, for example MTR → MOTOR, FLTR → FILTER and CND → CONDUIT.

### 4. Similarity scoring (`score_pairs`)

For each part-number pair:

| Score | How it is calculated |
|---|---|
| Description score | 50% RapidFuzz `token_set_ratio` + 50% TF-IDF cosine similarity on character 3–5-grams of the normalised descriptions |
| Part-number score | Shared prefix length ÷ length of the longer part number |
| Similarity | 40% part-number score + 60% description score |
| Size match | Whether the size numbers in both descriptions are the same (for example 2 x 6 x .312) |

### 5. Learned thresholds

| What | Method | Sample value |
|---|---|---|
| Description cut-off for "same kind of part" | Two-component Gaussian mixture on the description scores of all pairs. The cut-off is where the upper component's probability reaches 50%. | 55.6% |
| Part-number / description mismatch level | Mean of the lower mixture component | 32.6% |
| Weight effect on price | Huber (robust) regression of log price ratio on log weight ratio across matched pairs | elasticity 0.38 |
| Anomaly threshold | 3 × the robust standard deviation (1.4826 × MAD) of log(price ÷ peer price), limited to between 1.3× and 3× | 3× (200% above, or a third of, the peer price) |

### 6. Peer price and anomaly flags

For each part, the **peers** are its part-number matches whose description score is at or above the learned cut-off. At least `MIN_PEERS` (2) peers are needed.

- **Peer price**: the weighted median of the peers' prices, each adjusted for weight by (own weight ÷ peer weight)^elasticity (the factor is limited to 0.5–2). The weights are the description scores squared.
- **Overpriced**: log(price ÷ peer price) is at or above the threshold, and the part's robust z-score against its own peers is ≥ 2.
- **Underpriced**: the mirror image of overpriced.
- **Below margin floor**: margin is under the policy floor. This is the only check possible for parts without peers.
- **Anomaly score (0–100)**: an Isolation Forest on the log price ratio, z-score, margin and price level, expressed as a percentile rank. It is used for ranking and confidence.
- **Confidence (High, Medium or Low)**: combines the number of peers, the average description score and the anomaly score.

On the sample: 154 anomalies (81 overpriced, 48 underpriced, 25 below the margin floor).

### 7. Suggested price

```
suggested = peer price
  overpriced:   hold at last sold price if it lies between the peer price and the list price
  underpriced:  raise by at most "largest single increase" (default 50%)
  all flags:    never below cost ÷ (1 − margin floor)
  finally:      round to a sensible price point (nice_price)
```

Each flagged part gets a plain-English **explanation** that lists the comparison, the anomaly score, any size differences and which limit was applied.

### Outputs of `run_model`

| Output | Content |
|---|---|
| `res` | One row per part: normalised description, peer count and list, peer price, anomaly score, flag, confidence, suggested price, explanation |
| `m` | One row per part-number pair with its description, part-number and similarity scores |
| `issues` | Master-data checks: part-number/description mismatches, possible duplicates priced differently, missing weights, cost above price |
| `learned` | Learned variants and thresholds, for display and export |

## Application layer (`app.py`)

### Pages

| Step | Function | What it shows |
|---|---|---|
| 1 Load price list | `landing`, `page_load` | Upload card; after loading, KPI cards (parts, families, anomalies, audit entries) |
| 2 Match similar parts | `page_match` → `families_view`, `lone_parts_view` | Part-number families and their members; parts without similar parts (unique part number or too short to compare) |
| 3 Approve · reject · override | `page_review` | One anomaly at a time: figures, explanation, decision box and similar-parts table. A paged list of all anomalies is available. |
| 4 Audit & export | `page_audit` | Audit trail, send back for review, downloads |

The sidebar step menu and a **Next step** bar on each page highlight the next action, based on how many anomalies are still pending.

### State and caching

- `st.cache_data` caches reading the file and `fit()` (the engine run), keyed on the data and the policy settings. Moving between pages does not re-run the model.
- `st.session_state` holds the uploaded bytes, the current page, the selected anomaly, list paging and the view mode.

### Decisions and audit trail

- Every approve, reject, override, send back for review and policy change **appends** a row to `<file>_audit_trail.csv`. Rows are never edited or deleted.
- Columns: `timestamp, analyst, part_no, description, issue, action, list_price, suggested_price, final_price, note, model_reason`.
- The current decision for a part is its latest event. "Send back for review" clears it, so the part returns to the queue.
- `<file>_settings.json` stores the margin floor, the largest single increase and any excluded description variants for that price list.
- The storage folder defaults to `pricing_app/decisions/` and can be changed with `PRICING_DATA_DIR`.

### Exports

| Download | Content |
|---|---|
| Updated prices (CSV) | Every part with its decision, final price and who decided |
| Audit trail (CSV) | The full event log |
| Full analysis (Excel) | Sheets: Updated prices, Price anomalies, Audit trail, Description variants, Master data checks |

## Design decisions

- **Learned thresholds, few fixed rules.** Catalogues differ, so cut-offs come from each file's own distribution. Only the part-number rule, which is a business definition, is fixed.
- **Explainable flags.** Each flag comes with the peers, the peer price and a written reason, so analysts can check the model rather than trust a score.
- **Human in the loop.** The model never changes a price. Analysts decide, and the trail records who decided, when and why.
- **Files, not a database.** The append-only CSV keeps the tool easy to install and the trail easy to audit. A shared database is the natural next step for multi-user use.

## Extending

| To | Change |
|---|---|
| Change the part-number rule | `TRAILING_CHARS` and `MIN_PREFIX` in `engine.py` |
| Add known abbreviations | `DOMAIN_DICT` in `engine.py` |
| Recognise other column headers | `COLUMN_HINTS` in `engine.py` |
| Change how confidence or anomaly flags are decided | The flag and confidence block in `run_model` |
| Connect to an ERP or database | Replace `read_price_list` for input and the export functions in `page_audit` for write-back |

## Limitations

- Parts with no part-number sibling (3,933 in the sample) are checked only against the margin floor.
- Weight adjustment needs weights on both parts. Otherwise prices are compared without it.
- There are no user accounts. The analyst name is taken from the operating system or typed in the sidebar.
- The CSV audit trail suits one analyst or a small team. Use a database for concurrent editing.
