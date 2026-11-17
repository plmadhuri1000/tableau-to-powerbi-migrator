"""Read-only presentation helpers for run-level migration CSV evidence.

No totals are fabricated for missing files. Run-level TOTAL rows are excluded
from workbook comparisons to avoid double counting.
"""
from __future__ import annotations

import csv
import io
from pathlib import Path


def read_records(path: str | Path) -> list[dict[str, str]]:
    path = Path(path)
    if not path.is_file():
        return []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def workbook_records(records: list[dict[str, str]]) -> list[dict[str, str]]:
    return [r for r in records if r.get("record_type", "WORKBOOK") == "WORKBOOK"]


def total_record(records: list[dict[str, str]]) -> dict[str, str] | None:
    return next((r for r in records if r.get("record_type") == "TOTAL"), None)


def parse_count(value) -> int | None:
    try:
        if value is None or str(value).strip() == "":
            return None
        number = int(value)
        return number if number >= 0 else None
    except (ValueError, TypeError):
        return None


def coverage(record: dict[str, str]) -> float | None:
    native = parse_count(record.get("powerbi_native_worksheet_visuals"))
    source = parse_count(record.get("tableau_worksheets"))
    return (100.0 * native / source) if native is not None and source else None


def provenance_consistency(record: dict[str, str]) -> tuple[bool | None, str]:
    """Detect internally impossible attribution, not infer unknown origin."""
    converted = parse_count(record.get("dax_converted"))
    parts = [parse_count(record.get(k)) for k in (
        "dax_ai_authored_confirmed", "dax_ai_authored_python_promoted",
        "dax_python_authored_confirmed", "dax_authorship_unrecorded")]
    if converted is None or any(x is None for x in parts):
        return None, "DAX provenance reconciliation is unavailable."
    subtotal = sum(parts)
    if subtotal > converted:
        return False, f"Recorded DAX authorship ({subtotal}) exceeds converted calculations ({converted})."
    if subtotal < converted:
        return None, f"{converted - subtotal} converted calculation(s) lack a reconciled authorship record."
    return True, "Recorded DAX authorship reconciles with converted calculations."


def run_csv_paths(run_dir: str | Path) -> tuple[Path, Path]:
    root = Path(run_dir)
    return root / "migration_complete_summary.csv", root / "migration_object_details.csv"


def records_as_csv(records: list[dict[str, str]]) -> bytes:
    """Export only the selected workbook record, without aggregated TOTAL rows."""
    if not records:
        return b""
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=list(records[0]))
    writer.writeheader()
    writer.writerows(records)
    return buffer.getvalue().encode("utf-8-sig")
