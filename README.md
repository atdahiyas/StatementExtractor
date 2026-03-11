# PDF Statement to Excel Extractor

This app extracts statement metadata and transaction rows from TD-like credit card PDF statements and generates Excel outputs.

## What it outputs

For each PDF:
- `<statement_name>.xlsx`
- Sheets:
  - `StatementSummary`
  - `Transactions`
  - `CategorySummary`

For the whole batch:
- `combined_summary.xlsx`
- Sheets:
  - `StatementOverview`
  - `AllTransactions`
  - `CategoryRollup`

## Setup

```bash
cd /Users/Code/Desktop/PythonProject
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Usage

Single file:

```bash
python extract_statements.py "/path/to/statement.pdf" --output-dir ./outputs
```

Multiple files/folders/globs:

```bash
python extract_statements.py "/path/to/folder" "/path/to/*.pdf" --output-dir ./outputs
```

## Notes

- Built for TD Cash Back Visa Infinite style statements, but works for similar statement layouts.
- If a file has a significantly different layout, transaction extraction may be partial; the app still outputs statement-level summary fields where possible.
