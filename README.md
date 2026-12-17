# PriceAlign

AI-assisted price alignment for parts catalogues. Upload a price list, match similar parts by part number and description, flag prices that are out of line with their matches, and approve, reject or override each suggested price with a full audit trail.

## What it does

- **Matches similar parts.** Part numbers must be identical except for the last 1–2 characters, and the descriptions must mean the same thing. Abbreviations and misspellings such as BRK, BRAK and BRAKE are learned from the data.
- **Flags price anomalies.** It compares each part's price with the weighted price of its similar parts, adjusted for weight. Overpriced, underpriced and below-margin parts are flagged. The thresholds are learned from the price list itself.
- **Suggests a price within policy.** Suggested prices respect a minimum margin floor (default 30%) and a cap on the largest single increase (default 50%). Both limits can be edited in the app.
- **Keeps analysts in control.** Analysts review one anomaly at a time, with its similar parts and the reason it was flagged, and approve, reject or override each price. Every decision is written to an audit trail.
- **Exports the results.** The updated price list and the audit trail download as CSV or Excel.

## The four steps

1. **Load price list.** Upload a CSV, TSV or Excel file. Columns are recognised automatically.
2. **Match similar parts.** Browse part-number families, and parts that have no similar parts.
3. **Approve · reject · override.** Work through the flagged parts one at a time.
4. **Audit & export.** Review the decisions and download the results.

## Quick start

You need Python 3.11 or later.

```bash
cd pricing_app
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

On Windows you can instead double-click `pricing_app/run.bat`. The app opens at http://localhost:8501. To try it, upload `dummy_test_data.csv`.

## Documentation

| Document | Covers |
|---|---|
| [SETUP.md](SETUP.md) | Installation, input file format, pricing policy, data storage, running on a server, troubleshooting |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Components, model pipeline and learned thresholds, audit trail, design decisions, extending the app |
| [PriceAlign_Executive_Summary.pptx](PriceAlign_Executive_Summary.pptx) | Executive summary deck |

## Results on the sample price list

| | |
|---|---|
| Parts analysed | 7,009 (about 1.5 seconds) |
| Parts with similar parts | 3,076, in 944 part-number families |
| Description variants learned | 191 (for example MTR → MOTOR, FLTR → FILTER) |
| Price anomalies flagged | 154: 81 overpriced, 48 underpriced, 25 below the margin floor |

## Project layout

```
pricing_app/
  app.py             Streamlit user interface
  engine.py          matching, anomaly detection and price recommendations
  requirements.txt   Python dependencies
  run.bat            Windows launcher
dummy_test_data.csv                sample price list (7,009 parts)
PriceAlign_Executive_Summary.pptx  executive summary deck
README.md  SETUP.md  ARCHITECTURE.md
```

Decisions and settings are saved in `pricing_app/decisions/`, which git ignores. See [SETUP.md](SETUP.md#where-data-is-stored).

## Stack

Python, Streamlit, pandas, NumPy, scikit-learn, RapidFuzz, openpyxl.
