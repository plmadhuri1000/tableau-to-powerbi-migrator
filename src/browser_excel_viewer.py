"""Local, read-only browser access to generated pre-migration Excel workbooks.

The URL contains an opaque token, never a filesystem path or source workbook name.
No cloud upload, account, or external Excel service is needed.
"""
from __future__ import annotations

import io
import json
import re
import uuid
from pathlib import Path

from openpyxl import load_workbook

_TOKEN = re.compile(r"^[a-f0-9]{32}$")


def report_directory(root: Path) -> Path:
    return Path(root) / ".streamlit" / "pre_analysis_reports"


def publish_report(root: Path, workbook_name: str, excel_bytes: bytes) -> str:
    """Persist the exact generated XLSX so a separate browser tab can read it."""
    # Validate before publishing; this is the same XLSX handed to the download button.
    book = load_workbook(io.BytesIO(excel_bytes), read_only=True, data_only=True)
    try:
        if not book.sheetnames:
            raise ValueError("Excel report must contain at least one worksheet")
    finally:
        book.close()
    directory = report_directory(root)
    directory.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex
    (directory / f"{token}.xlsx").write_bytes(excel_bytes)
    (directory / f"{token}.json").write_text(
        json.dumps({"workbook": Path(workbook_name).name}), encoding="utf-8"
    )
    return token


def load_report(root: Path, token: str):
    """Return (name, XLSX bytes, ordered sheet row data) for a valid published token."""
    if not isinstance(token, str) or not _TOKEN.fullmatch(token):
        raise ValueError("Invalid report link")
    directory = report_directory(root)
    xlsx_path = directory / f"{token}.xlsx"
    metadata_path = directory / f"{token}.json"
    if not xlsx_path.is_file() or not metadata_path.is_file():
        raise FileNotFoundError("This report is unavailable. Run pre-migration analysis again.")
    data = xlsx_path.read_bytes()
    info = json.loads(metadata_path.read_text(encoding="utf-8"))
    sheets = {}
    book = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    try:
        for sheet in book.worksheets:
            rows = list(sheet.values)
            headers = [str(value) if value is not None else f"Column {i+1}"
                       for i, value in enumerate(rows[0])] if rows else []
            sheets[sheet.title] = (headers, list(rows[1:]))
    finally:
        book.close()
    return info["workbook"], data, sheets
