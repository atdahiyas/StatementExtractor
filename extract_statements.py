#!/usr/bin/env python3
from __future__ import annotations

import argparse
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable

import pandas as pd
import pdfplumber


MONEY_RE = re.compile(r"-?\$?\d{1,3}(?:,\d{3})*\.\d{2}(?:\s*CR)?", re.IGNORECASE)
DATE_RE = re.compile(r"^([A-Za-z]{3}\s*\d{1,2})(?:\s+([A-Za-z]{3}\s*\d{1,2}))?\s+(.+?)\s+(-?\$?\d[\d,]*\.\d{2}(?:\s*CR)?)$", re.IGNORECASE)
DATE_TOKEN_RE = re.compile(r"^[A-Z]{3}\s*\d{1,2}$")

CATEGORY_RULES = {
    "groceries": ["grocery", "supermarket", "sobeys", "metro", "costco", "walmart"],
    "gas": ["gas", "shell", "esso", "petro", "fuel"],
    "restaurant": ["restaurant", "cafe", "coffee", "mcdonald", "starbucks", "uber eats", "doordash"],
    "travel": ["air", "hotel", "booking", "expedia", "uber", "lyft", "taxi"],
    "shopping": ["amazon", "store", "shop", "mall", "pharmacy", "drug"],
    "utilities": ["hydro", "electric", "internet", "mobile", "phone", "utility"],
    "payment_or_credit": ["payment", "credit", "refund"],
}


@dataclass
class StatementSummary:
    source_file: str
    account_ending: str | None
    statement_date: str | None
    period_start: str | None
    period_end: str | None
    previous_balance: float | None
    payments_credits: float | None
    purchases_debits: float | None
    cash_advances: float | None
    interest_fees: float | None
    new_balance: float | None
    minimum_payment: float | None
    payment_due_date: str | None
    detected_transactions: int
    total_detected_spend: float


def parse_money(value: str | None) -> float | None:
    if not value:
        return None
    text = value.strip().replace("$", "").replace(",", "")
    is_credit = "CR" in text.upper()
    text = text.upper().replace("CR", "").strip()
    try:
        amount = float(text)
    except ValueError:
        return None
    return -amount if is_credit else amount


def detect_category(description: str) -> str:
    description_l = description.lower()
    for category, keywords in CATEGORY_RULES.items():
        if any(k in description_l for k in keywords):
            return category
    return "other"


def extract_first(pattern: str, text: str, flags: int = re.IGNORECASE) -> str | None:
    match = re.search(pattern, text, flags)
    return match.group(1).strip() if match else None


def extract_money_near_label(text: str, labels: Iterable[str]) -> float | None:
    for line in text.splitlines():
        line_l = line.lower()
        if any(label in line_l for label in labels):
            hit = MONEY_RE.search(line)
            if hit:
                return parse_money(hit.group(0))
    return None


def parse_statement_period(text: str) -> tuple[str | None, str | None]:
    patterns = [
        r"(?:[A-Za-z]{3,9}\s+)?statement\s*period\s*[:\-]?\s*([A-Za-z]{3,9}\s*\d{1,2},?\s*\d{4})\s*(?:to|\-)\s*([A-Za-z]{3,9}\s*\d{1,2},?\s*\d{4})",
        r"from\s*([A-Za-z]{3,9}\s*\d{1,2},?\s*\d{4})\s*(?:to|\-)\s*([A-Za-z]{3,9}\s*\d{1,2},?\s*\d{4})",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return normalize_date(match.group(1)), normalize_date(match.group(2))
    return None, None


def normalize_date(text: str | None) -> str | None:
    if not text:
        return None
    candidates = ["%b %d, %Y", "%b %d %Y", "%B %d, %Y", "%B %d %Y", "%Y-%m-%d"]
    cleaned = re.sub(r"\s+", " ", text.strip())
    cleaned = re.sub(r"([A-Za-z]{3})\.", r"\1", cleaned)
    cleaned = re.sub(r"([A-Za-z]{3,9})(\d{1,2}),(\d{4})", r"\1 \2, \3", cleaned)
    cleaned = re.sub(r"([A-Za-z]{3,9})(\d{1,2}) (\d{4})", r"\1 \2 \3", cleaned)
    for fmt in candidates:
        try:
            return datetime.strptime(cleaned, fmt).date().isoformat()
        except ValueError:
            pass
    return None


def infer_statement_year(summary_date: str | None) -> int:
    if summary_date:
        return datetime.fromisoformat(summary_date).year
    return datetime.now().year


def parse_transactions_from_text(all_text: str, inferred_year: int, end_month: int | None) -> pd.DataFrame:
    rows: list[dict] = []

    for line in all_text.splitlines():
        line = re.sub(r"\s+", " ", line).strip()
        match = DATE_RE.match(line)
        if not match:
            continue

        trans_date_text = match.group(1)
        post_date_text = match.group(2)
        description = match.group(3).strip()
        amount_text = match.group(4)

        trans_date = parse_month_day(trans_date_text, inferred_year, end_month)
        post_date = parse_month_day(post_date_text, inferred_year, end_month) if post_date_text else None
        amount = parse_money(amount_text)

        if trans_date and amount is not None:
            rows.append(
                {
                    "transaction_date": trans_date,
                    "posting_date": post_date,
                    "description": description,
                    "amount": amount,
                    "category": detect_category(description),
                    "source": "text",
                }
            )

    return pd.DataFrame(rows)


def parse_month_day(text: str | None, year: int, end_month: int | None) -> str | None:
    if not text:
        return None
    text = re.sub(r"\s+", " ", text.strip())
    if re.match(r"^[A-Za-z]{3}\d{1,2}$", text):
        text = f"{text[:3]} {text[3:]}"
    parts = text.split()
    if len(parts) != 2:
        return None
    month_text = parts[0].strip().upper()
    day_text = parts[1].strip()
    month_map = {
        "JAN": 1,
        "FEB": 2,
        "MAR": 3,
        "APR": 4,
        "MAY": 5,
        "JUN": 6,
        "JUL": 7,
        "AUG": 8,
        "SEP": 9,
        "OCT": 10,
        "NOV": 11,
        "DEC": 12,
    }
    month = month_map.get(month_text[:3])
    if not month:
        return None
    try:
        day = int(day_text)
    except ValueError:
        return None
    final_year = year
    if end_month is not None and month > end_month:
        final_year = year - 1
    try:
        return datetime(final_year, month, day).date().isoformat()
    except ValueError:
        return None
    return None


def parse_transactions_from_tables(pdf_path: Path, inferred_year: int, end_month: int | None) -> pd.DataFrame:
    rows: list[dict] = []
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            tables = page.extract_tables() or []
            for table in tables:
                for raw_row in table:
                    cells = [re.sub(r"\s+", " ", (c or "")).strip() for c in raw_row]
                    joined = " | ".join(cells)
                    hit = DATE_RE.search(joined)
                    if not hit:
                        continue

                    trans_date = parse_month_day(hit.group(1), inferred_year, end_month)
                    post_date = parse_month_day(hit.group(2), inferred_year, end_month) if hit.group(2) else None
                    description = hit.group(3).strip()
                    amount = parse_money(hit.group(4))

                    if trans_date and amount is not None:
                        rows.append(
                            {
                                "transaction_date": trans_date,
                                "posting_date": post_date,
                                "description": description,
                                "amount": amount,
                                "category": detect_category(description),
                                "source": "table",
                            }
                        )
    return pd.DataFrame(rows)


def group_words_by_line(words: list[dict], y_tolerance: float = 2.0) -> list[list[dict]]:
    if not words:
        return []
    words_sorted = sorted(words, key=lambda w: (w["top"], w["x0"]))
    lines: list[list[dict]] = []
    current: list[dict] = []
    current_top = words_sorted[0]["top"]
    for word in words_sorted:
        if abs(word["top"] - current_top) <= y_tolerance:
            current.append(word)
        else:
            lines.append(current)
            current = [word]
            current_top = word["top"]
    if current:
        lines.append(current)
    return lines


def extract_transaction_section_words(words: list[dict]) -> tuple[list[dict], dict[str, float] | None]:
    header_words = [w for w in words if w["text"] in {"TRANSACTION", "POSTING", "DATE", "ACTIVITYDESCRIPTION", "AMOUNT($)"}]
    if not header_words:
        return [], None

    # Identify header line by ACTIVITYDESCRIPTION and AMOUNT($)
    header_line_top = None
    for w in header_words:
        if w["text"] == "ACTIVITYDESCRIPTION":
            header_line_top = w["top"]
            break
    if header_line_top is None:
        header_line_top = min(w["top"] for w in header_words)

    # Derive column x positions from header
    date_words = [w for w in header_words if w["text"] == "DATE" and abs(w["top"] - header_line_top) < 5]
    if len(date_words) < 2:
        return [], None
    date_words = sorted(date_words, key=lambda w: w["x0"])
    col_tx_date = date_words[0]["x0"]
    col_post_date = date_words[1]["x0"]

    col_desc = next((w["x0"] for w in header_words if w["text"] == "ACTIVITYDESCRIPTION"), None)
    col_amount = next((w["x0"] for w in header_words if w["text"] == "AMOUNT($)"), None)
    if col_desc is None or col_amount is None:
        return [], None

    # Select words below header
    data_words = [w for w in words if w["top"] > header_line_top + 3]
    return data_words, {
        "tx_date": col_tx_date,
        "post_date": col_post_date,
        "desc": col_desc,
        "amount": col_amount,
    }


def parse_transactions_from_words(pdf_path: Path, inferred_year: int, end_month: int | None) -> pd.DataFrame:
    rows: list[dict] = []
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            words = page.extract_words() or []
            data_words, cols = extract_transaction_section_words(words)
            if not cols:
                continue

            lines = group_words_by_line(data_words, y_tolerance=2.0)
            current_txn = None

            for line in lines:
                line_text = " ".join(w["text"] for w in line)
                if "CALCULATING" in line_text.upper() or "NEWBALANCE" in line_text.upper():
                    continue

                tx_words = [w for w in line if w["x0"] < cols["post_date"] - 2]
                post_words = [w for w in line if cols["post_date"] - 2 <= w["x0"] < cols["desc"] - 2]
                desc_words = [w for w in line if cols["desc"] - 2 <= w["x0"] < cols["amount"] - 2]
                amount_words = [w for w in line if w["x0"] >= cols["amount"] - 2]

                tx_text = "".join(w["text"] for w in tx_words)
                post_text = "".join(w["text"] for w in post_words)
                desc_text = " ".join(w["text"] for w in sorted(desc_words, key=lambda w: w["x0"]))
                amount_text = " ".join(w["text"] for w in sorted(amount_words, key=lambda w: w["x0"]))

                has_tx_date = bool(tx_text) and DATE_TOKEN_RE.match(tx_text.upper())
                has_amount = bool(MONEY_RE.search(amount_text))

                if has_tx_date and has_amount:
                    tx_date = parse_month_day(tx_text, inferred_year, end_month)
                    post_date = parse_month_day(post_text, inferred_year, end_month) if post_text else None
                    amount = parse_money(MONEY_RE.search(amount_text).group(0))

                    if tx_date and amount is not None:
                        current_txn = {
                            "transaction_date": tx_date,
                            "posting_date": post_date,
                            "description": desc_text.strip(),
                            "amount": amount,
                            "category": detect_category(desc_text),
                            "source": "words",
                        }
                        rows.append(current_txn)
                else:
                    # Continuation line for description
                    if current_txn and desc_text:
                        current_txn["description"] = f"{current_txn['description']} {desc_text}".strip()

    return pd.DataFrame(rows)


def parse_cibc_transactions_from_text(page_text: str, inferred_year: int, end_month: int | None) -> pd.DataFrame:
    rows: list[dict] = []
    for raw in page_text.splitlines():
        line = re.sub(r"\s+", " ", raw).strip()
        if not line:
            continue
        if line.startswith("Ý"):
            continue
        if any(
            token in line
            for token in [
                "Transactions",
                "Trans Post",
                "date date",
                "Your payments",
                "Your new charges",
                "Total payments",
                "Total for",
                "Spend Categories",
                "Card number",
                "Page ",
            ]
        ):
            continue

        match = re.match(
            r"^([A-Za-z]{3}\s+\d{1,2})\s+([A-Za-z]{3}\s+\d{1,2})\s+(.+?)\s+(-?\d[\d,]*\.\d{2})$",
            line,
        )
        if not match:
            continue

        trans_date_text = match.group(1)
        post_date_text = match.group(2)
        description = match.group(3).strip()
        amount_text = match.group(4)

        trans_date = parse_month_day(trans_date_text, inferred_year, end_month)
        post_date = parse_month_day(post_date_text, inferred_year, end_month)
        amount = parse_money(amount_text)

        if trans_date and amount is not None:
            rows.append(
                {
                    "transaction_date": trans_date,
                    "posting_date": post_date,
                    "description": description,
                    "amount": amount,
                    "category": detect_category(description),
                    "source": "cibc_text",
                }
            )

    return pd.DataFrame(rows)


def parse_statement(pdf_path: Path) -> tuple[StatementSummary, pd.DataFrame]:
    with pdfplumber.open(pdf_path) as pdf:
        page_text = [(page.extract_text() or "") for page in pdf.pages]

    full_text = "\n".join(page_text)

    account_ending = (
        extract_first(r"ending\s+in\s+(\d{4})", full_text)
        or extract_first(r"card[_\s]*(\d{4})", pdf_path.name)
        or extract_first(r"(\d{4})(?!.*\d)", pdf_path.stem)
    )
    statement_date = normalize_date(
        extract_first(r"statement\s*date\s*[:\-]?\s*([A-Za-z]{3,9}\s*\d{1,2},?\s*\d{4})", full_text)
    )
    period_start, period_end = parse_statement_period(full_text)

    summary = StatementSummary(
        source_file=pdf_path.name,
        account_ending=account_ending,
        statement_date=statement_date,
        period_start=period_start,
        period_end=period_end,
        previous_balance=extract_money_near_label(full_text, ["previous balance", "opening balance"]),
        payments_credits=extract_money_near_label(full_text, ["payments and credits", "payments/credits"]),
        purchases_debits=extract_money_near_label(full_text, ["purchases and debits", "purchases/debits"]),
        cash_advances=extract_money_near_label(full_text, ["cash advances"]),
        interest_fees=extract_money_near_label(full_text, ["interest", "fees"]),
        new_balance=extract_money_near_label(full_text, ["new balance", "closing balance"]),
        minimum_payment=extract_money_near_label(full_text, ["minimum payment"]),
        payment_due_date=normalize_date(
            extract_first(r"payment\s*due\s*date\s*[:\-]?\s*([A-Za-z]{3,9}\s*\d{1,2},?\s*\d{4})", full_text)
        ),
        detected_transactions=0,
        total_detected_spend=0.0,
    )

    year_for_transactions = infer_statement_year(statement_date or period_end)
    end_month = None
    if period_end:
        try:
            end_month = datetime.fromisoformat(period_end).month
        except ValueError:
            end_month = None

    if "CIBC Costco World Mastercard" in full_text:
        cibc_frames = [
            parse_cibc_transactions_from_text(page, year_for_transactions, end_month) for page in page_text
        ]
        word_df = pd.concat(cibc_frames, ignore_index=True) if cibc_frames else pd.DataFrame()
        table_df = pd.DataFrame()
        text_df = pd.DataFrame()
        txns = word_df
    else:
        word_df = parse_transactions_from_words(pdf_path, year_for_transactions, end_month)
        table_df = parse_transactions_from_tables(pdf_path, year_for_transactions, end_month)
        text_df = parse_transactions_from_text(full_text, year_for_transactions, end_month)

        if not word_df.empty:
            txns = pd.concat([word_df, table_df], ignore_index=True)
        else:
            txns = pd.concat([table_df, text_df], ignore_index=True)

    if not txns.empty:
        txns.drop_duplicates(subset=["transaction_date", "description", "amount"], inplace=True)
        txns.sort_values(["transaction_date", "description"], inplace=True)

    spend = txns[txns["amount"] > 0]["amount"].sum() if not txns.empty else 0.0
    summary.detected_transactions = int(len(txns))
    summary.total_detected_spend = float(spend)

    return summary, txns


def write_excel_output(output_path: Path, summary: StatementSummary, txns: pd.DataFrame) -> None:
    summary_df = pd.DataFrame([asdict(summary)])

    if txns.empty:
        category_df = pd.DataFrame(columns=["category", "count", "total_amount"])
        txns_out = pd.DataFrame(columns=["Transaction Date", "Activity Description", "Amount($)"])
    else:
        category_df = (
            txns.groupby("category", as_index=False)
            .agg(count=("amount", "size"), total_amount=("amount", "sum"))
            .sort_values("total_amount", ascending=False)
        )
        txns_out = txns[["transaction_date", "description", "amount"]].rename(
            columns={
                "transaction_date": "Transaction Date",
                "description": "Activity Description",
                "amount": "Amount($)",
            }
        )

    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        summary_df.to_excel(writer, index=False, sheet_name="StatementSummary")
        txns_out.to_excel(writer, index=False, sheet_name="Transactions")
        category_df.to_excel(writer, index=False, sheet_name="CategorySummary")


def discover_pdf_files(input_paths: list[str]) -> list[Path]:
    pdfs: list[Path] = []
    for raw in input_paths:
        path = Path(raw).expanduser()
        if path.is_file() and path.suffix.lower() == ".pdf":
            pdfs.append(path)
        elif path.is_dir():
            pdfs.extend(sorted(path.glob("*.pdf")))
        else:
            for resolved in path.parent.glob(path.name):
                if resolved.is_file() and resolved.suffix.lower() == ".pdf":
                    pdfs.append(resolved)
    unique = sorted({p.resolve() for p in pdfs})
    return unique


def discover_input_files(input_paths: list[str]) -> list[Path]:
    files: list[Path] = []
    valid_exts = {".pdf", ".csv", ".xlsx", ".xls"}
    for raw in input_paths:
        path = Path(raw).expanduser()
        if path.is_file() and path.suffix.lower() in valid_exts:
            files.append(path)
        elif path.is_dir():
            for ext in valid_exts:
                files.extend(sorted(path.glob(f"*{ext}")))
        else:
            for resolved in path.parent.glob(path.name):
                if resolved.is_file() and resolved.suffix.lower() in valid_exts:
                    files.append(resolved)
    unique = sorted({p.resolve() for p in files})
    return unique


def parse_tabular_file(path: Path) -> pd.DataFrame:
    if path.suffix.lower() == ".csv":
        with path.open("r", encoding="utf-8-sig", errors="replace") as handle:
            lines = handle.readlines()
        header_idx = None
        for idx, line in enumerate(lines):
            if "Transaction Date" in line and "Description" in line:
                header_idx = idx
                break
        if header_idx is not None:
            df = pd.read_csv(path, skiprows=header_idx)
        else:
            df = pd.read_csv(path, header=None)
    else:
        xls = pd.ExcelFile(path)
        preferred = ["Transactions", "AllTransactions"]
        sheet_to_use = None
        for sheet in preferred:
            if sheet in xls.sheet_names:
                sheet_to_use = sheet
                break
        if sheet_to_use is None:
            # Find any sheet with required columns
            required_lower = {"transaction date", "activity description", "amount($)"}
            for sheet in xls.sheet_names:
                tmp = pd.read_excel(xls, sheet_name=sheet, nrows=5)
                tmp.columns = [str(c).strip().lower() for c in tmp.columns]
                if required_lower.issubset(set(tmp.columns)):
                    sheet_to_use = sheet
                    break
        if sheet_to_use is None:
            sheet_to_use = xls.sheet_names[0]
        df = pd.read_excel(xls, sheet_name=sheet_to_use)

    df.columns = [str(c).strip() for c in df.columns]
    if all(str(c).isdigit() for c in df.columns) and df.shape[1] >= 4:
        date_col, desc_col, debit_col, credit_col = df.columns[:4]
        tmp = df[[date_col, desc_col, debit_col, credit_col]].copy()
        tmp.columns = ["Transaction Date", "Activity Description", "Debit", "Credit"]
        tmp["Amount($)"] = tmp["Debit"].where(tmp["Debit"].notna(), -tmp["Credit"].fillna(0))
        df = tmp[["Transaction Date", "Activity Description", "Amount($)"]].copy()
    else:
        col_map = {
            "transaction date": "Transaction Date",
            "posted date": "Posted Date",
            "posting date": "Posted Date",
            "activity description": "Activity Description",
            "description": "Activity Description",
            "transaction amount": "Amount($)",
            "amount($)": "Amount($)",
            "amount": "Amount($)",
        }
        normalized = {c: col_map.get(c.lower().strip(), c) for c in df.columns}
        df.rename(columns=normalized, inplace=True)

    required = ["Transaction Date", "Activity Description", "Amount($)"]
    if not all(col in df.columns for col in required):
        missing = [c for c in required if c not in df.columns]
        raise ValueError(f"{path.name} is missing required columns: {', '.join(missing)}")

    df = df[required].copy()
    df["Transaction Date"] = normalize_date_series(df["Transaction Date"])
    df["Amount($)"] = pd.to_numeric(df["Amount($)"].astype(str).str.replace(",", ""), errors="coerce")
    return df


def filter_transactions_by_date(df: pd.DataFrame, date_col: str, start_date: datetime.date, end_date: datetime.date) -> pd.DataFrame:
    if df.empty or date_col not in df.columns:
        return df
    parsed = pd.to_datetime(df[date_col], errors="coerce").dt.date
    mask = (parsed >= start_date) & (parsed <= end_date)
    return df.loc[mask].copy()


def normalize_date_series(series: pd.Series) -> pd.Series:
    s = series.astype(str).str.strip()
    parsed = pd.to_datetime(s, errors="coerce")
    mask_ymd = s.str.fullmatch(r"\d{8}")
    if mask_ymd.any():
        parsed.loc[mask_ymd] = pd.to_datetime(s[mask_ymd], format="%Y%m%d", errors="coerce")
    return parsed.dt.date.astype("string")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Extract statement data from TD-like credit card PDFs and merge with CSV/XLSX inputs."
    )
    parser.add_argument(
        "inputs",
        nargs="+",
        help="One or more PDF/CSV/XLSX files, directories, or globs (e.g. ./inputs/*)",
    )
    parser.add_argument(
        "--output-dir",
        default="./outputs",
        help="Directory where per-file and combined Excel outputs will be written.",
    )
    args = parser.parse_args()

    input_files = discover_input_files(args.inputs)
    if not input_files:
        raise SystemExit("No PDF/CSV/XLSX files found from the provided inputs.")

    out_dir = Path(args.output_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    all_summaries: list[StatementSummary] = []
    all_transactions: list[pd.DataFrame] = []
    today = datetime.now().date()
    first_of_current = today.replace(day=1)
    end_date = first_of_current - timedelta(days=1)
    start_date = end_date.replace(day=1)

    for input_file in input_files:
        if input_file.suffix.lower() == ".pdf":
            summary, txns = parse_statement(input_file)
            txns = filter_transactions_by_date(txns, "transaction_date", start_date, end_date)
            summary.detected_transactions = int(len(txns))
            summary.total_detected_spend = float(txns[txns["amount"] > 0]["amount"].sum()) if not txns.empty else 0.0
            stem = re.sub(r"[^A-Za-z0-9._-]+", "_", input_file.stem)
            per_file_output = out_dir / f"{stem}.xlsx"
            write_excel_output(per_file_output, summary, txns)

            txns_out = txns.copy()
            if not txns_out.empty:
                txns_out = txns_out[["transaction_date", "description", "amount"]].rename(
                    columns={
                        "transaction_date": "Transaction Date",
                        "description": "Activity Description",
                        "amount": "Amount($)",
                    }
                )
                txns_out.insert(0, "source_file", input_file.name)
                all_transactions.append(txns_out)

            all_summaries.append(summary)
            print(f"Processed {input_file.name} -> {per_file_output.name} ({len(txns)} transactions)")
        else:
            txns_out = parse_tabular_file(input_file)
            txns_out = filter_transactions_by_date(txns_out, "Transaction Date", start_date, end_date)
            txns_out.insert(0, "source_file", input_file.name)
            all_transactions.append(txns_out)
            summary = StatementSummary(
                source_file=input_file.name,
                account_ending=None,
                statement_date=None,
                period_start=None,
                period_end=None,
                previous_balance=None,
                payments_credits=None,
                purchases_debits=None,
                cash_advances=None,
                interest_fees=None,
                new_balance=None,
                minimum_payment=None,
                payment_due_date=None,
                detected_transactions=len(txns_out),
                total_detected_spend=float(txns_out["Amount($)"].fillna(0).sum()),
            )
            all_summaries.append(summary)
            print(f"Processed {input_file.name} (tabular) ({len(txns_out)} rows)")

    overview_df = pd.DataFrame([asdict(s) for s in all_summaries])
    combined_txns_df = pd.concat(all_transactions, ignore_index=True) if all_transactions else pd.DataFrame()

    combined_file = out_dir / "combined_summary.xlsx"
    with pd.ExcelWriter(combined_file, engine="openpyxl") as writer:
        overview_df.to_excel(writer, index=False, sheet_name="StatementOverview")
        combined_txns_df.to_excel(writer, index=False, sheet_name="AllTransactions")

        if not combined_txns_df.empty:
            category_rollup = (
                combined_txns_df.groupby("source_file", as_index=False)
                .agg(count=("Amount($)", "size"), total_amount=("Amount($)", "sum"))
                .sort_values("total_amount", ascending=False)
            )
        else:
            category_rollup = pd.DataFrame(columns=["source_file", "count", "total_amount"])
        category_rollup.to_excel(writer, index=False, sheet_name="CategoryRollup")

    print(f"Combined workbook written to {combined_file}")


if __name__ == "__main__":
    main()
