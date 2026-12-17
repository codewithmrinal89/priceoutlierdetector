# Setup

How to install, run and configure PriceAlign on your own machine.

## Requirements

- Python 3.11 or later (developed on Python 3.14)
- About 700 MB of disk space for the virtual environment
- A modern browser (Chrome, Edge, Firefox or Safari)

The Python packages are listed in [`pricing_app/requirements.txt`](pricing_app/requirements.txt): pandas, NumPy, Streamlit, scikit-learn, RapidFuzz and openpyxl.

## Install and run

### Windows (quickest)

Double-click `pricing_app\run.bat`, or run it from a terminal:

```bat
pricing_app\run.bat
```

The first run creates a virtual environment in `pricing_app\.venv` and installs the packages, which takes a few minutes. Later runs start the app straight away.

### Windows, macOS or Linux (manual)

```bash
git clone <repository-url>
cd <repository-folder>/pricing_app

python -m venv .venv
# Windows (PowerShell):  .venv\Scripts\Activate.ps1
# Windows (cmd):         .venv\Scripts\activate.bat
# macOS / Linux:         source .venv/bin/activate

pip install -r requirements.txt
streamlit run app.py
```

Streamlit opens the app at **http://localhost:8501**. If it doesn't open by itself, go to that address in your browser.

### First use

1. On the start screen, drag a price list onto the upload box, or click **Upload**.
2. To try the app with sample data, upload `dummy_test_data.csv` from the repository root (7,009 parts).
3. Follow the highlighted **Next step** through the four steps.

## Input file

PriceAlign reads CSV, TSV, TXT and Excel (`.xlsx`, `.xls`) files. Columns are recognised from their headers, so the exact names don't matter as long as they contain the hint words below (case is ignored).

| Field | Required | Recognised when the header contains | Sample header |
|---|---|---|---|
| Part number | yes | `part`, `item`, `material`, or is `PN` | `Clone_Part_No` |
| Description | yes | `desc` | `Description` |
| List price | yes | `price` (but not cost, sold, last or cust) | `Clone_Price` |
| Cost | recommended | `cost` | `Clone_Best_Cost` |
| Margin % | optional | `cm` or `margin` | `CM%` |
| Last sold price | optional | `sold` or `last` | `Customer Lat Sold Price` |
| Weight | optional | `weight`, or is `WT` | `Clone_Weight` |
| Weight unit | optional | `uom` or `unit` | `Wt UOM Code` |

Without cost there is no margin check. Without weight, prices are compared without adjusting for weight.

## Configuration

### Pricing policy (in the app)

In step 3, open **Pricing policy** to change:

| Setting | Default | Effect |
|---|---|---|
| Minimum margin floor | 30% | Suggested prices never go below cost ÷ (1 − floor). Parts under the floor are flagged. |
| Largest single increase | 50% | Underpriced parts are raised by at most this much in one step. |

Each price list has its own settings. A change recalculates the suggested prices and is recorded in the audit trail.

### Where data is stored

Decisions and settings are saved as files, one set per price list, named after the uploaded file:

```
pricing_app/decisions/<file-name>_audit_trail.csv   every decision and policy change (append-only)
pricing_app/decisions/<file-name>_settings.json     pricing policy for that price list
```

This folder is in `.gitignore`. To store the files somewhere else, such as a shared drive, set `PRICING_DATA_DIR` before starting the app:

```bash
# Windows (PowerShell)
$env:PRICING_DATA_DIR = "D:\PricingDecisions"; streamlit run app.py

# macOS / Linux
PRICING_DATA_DIR=/data/pricing streamlit run app.py
```

The analyst name recorded in the audit trail defaults to your operating-system user name. You can change it in the sidebar.

### Model constants

These business rules are constants at the top of [`pricing_app/engine.py`](pricing_app/engine.py):

| Constant | Default | Meaning |
|---|---|---|
| `TRAILING_CHARS` | 2 | Matching part numbers may differ only in this many final characters |
| `MIN_PREFIX` | 5 | The shared part of the number must be at least this long |
| `MIN_PEERS` | 2 | A part needs at least this many similar parts for a price comparison |

All other thresholds are learned from each price list. See [ARCHITECTURE.md](ARCHITECTURE.md).

## Running on a server

To let colleagues use one shared instance on your network:

```bash
streamlit run app.py --server.headless true --server.port 8501 --server.address 0.0.0.0
```

Point `PRICING_DATA_DIR` at storage that is backed up. The app has no login of its own, so run it only on a trusted network or behind your organisation's authentication.

## Troubleshooting

| Problem | Fix |
|---|---|
| `python` is not recognised | Install Python from python.org and tick **Add Python to PATH**, or use `py` instead of `python` on Windows. |
| Port 8501 is already in use | Start on another port: `streamlit run app.py --server.port 8502`. |
| Code changes don't appear | Refresh the browser. After changing `engine.py`, stop the app (Ctrl+C) and start it again. |
| An upload shows no anomalies | Check that the part number, description and price columns were recognised (see [Input file](#input-file)). |
| You want to start a price list afresh | Stop the app and delete or move that file's `_audit_trail.csv` and `_settings.json` from the data folder. |
