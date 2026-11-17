"""Independent reference values for checking a migrated report.

Reads the materialised source data of a workbook and computes simple, unambiguous totals
straight from the rows, with no DAX involved:
    - sum of each numeric column (e.g. total Sales)
    - distinct count of each ID-like column (e.g. distinct Order IDs)
    - the same sums and counts per year of the first date column

Output: documentation/verification_reference.csv, one row per check, with the expected
value. A person compares these with the matching Power BI cards. A mismatch means a
measure is wrong; a match confirms that check only.
"""
from __future__ import annotations

import csv
import re
import warnings
from pathlib import Path
from typing import Any

import pandas as pd

HEADERS = ["check", "column", "period", "expected", "power_bi_card_value", "matches"]


def _load_tables(workbook_dir: Path) -> dict[str, pd.DataFrame]:
    tables: dict[str, pd.DataFrame] = {}
    for path in sorted((workbook_dir / "materialized_source" / "tables").glob("*.csv")):
        try:
            tables[path.stem] = pd.read_csv(path, encoding="utf-8-sig", low_memory=False)
        except Exception:
            continue
    return tables


CODE_WORDS = re.compile(r"(postal|zip|code|row|phone|year|month|day|number)", re.IGNORECASE)


def _is_id_column(name: str) -> bool:
    lower = name.lower()
    return lower.endswith(" id") or lower == "id" or lower.endswith("_id")


def _is_measure_column(name: str) -> bool:
    """Numeric columns that are real quantities, not codes, keys or dates."""
    return not _is_id_column(name) and not CODE_WORDS.search(name)


def _dates(series: pd.Series) -> pd.Series:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return pd.to_datetime(series, errors="coerce")


def reference_rows(df: pd.DataFrame, table: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    date_cols = [c for c in df.columns if _dates(df[c]).notna().mean() > 0.9
                 and not pd.api.types.is_numeric_dtype(df[c])]
    year = None
    if date_cols:
        year = _dates(df[date_cols[0]]).dt.year
    for col in df.columns:
        if pd.api.types.is_numeric_dtype(df[col]) and _is_measure_column(str(col)):
            rows.append({"check": f"{table}: sum of {col}", "column": col, "period": "all",
                         "expected": round(float(df[col].sum()), 2)})
            if year is not None:
                for y, value in df.groupby(year)[col].sum().items():
                    if pd.notna(y):
                        rows.append({"check": f"{table}: sum of {col}", "column": col,
                                     "period": int(y), "expected": round(float(value), 2)})
        elif _is_id_column(str(col)):
            rows.append({"check": f"{table}: distinct {col}", "column": col, "period": "all",
                         "expected": int(df[col].nunique())})
            if year is not None:
                for y, value in df.groupby(year)[col].nunique().items():
                    if pd.notna(y):
                        rows.append({"check": f"{table}: distinct {col}", "column": col,
                                     "period": int(y), "expected": int(value)})
    return rows


def write_reference(workbook_dir: str | Path) -> Path | None:
    root = Path(workbook_dir)
    tables = _load_tables(root)
    rows: list[dict[str, Any]] = []
    for name, df in tables.items():
        rows.extend(reference_rows(df, name))
    if not rows:
        return None
    out_dir = root / "documentation"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "verification_reference.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=HEADERS)
        writer.writeheader()
        for row in rows:
            writer.writerow({"check": row["check"], "column": row["column"], "period": row["period"],
                             "expected": row["expected"], "power_bi_card_value": "", "matches": ""})
    return path
