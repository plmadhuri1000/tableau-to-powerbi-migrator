"""Protect workbook isolation in dashboard exports and presentation."""
from pathlib import Path
import csv
import io

from src.dashboard_migration_csv import records_as_csv, workbook_records


def test_workbook_specific_export_does_not_inject_totals():
    source = [{"record_type": "WORKBOOK", "workbook": "Workbook A", "dax_converted": "2"},
              {"record_type": "WORKBOOK", "workbook": "Workbook B", "dax_converted": "7"},
              {"record_type": "TOTAL", "workbook": "TOTAL", "dax_converted": "9"}]
    selected = next(row for row in workbook_records(source) if row["workbook"] == "Workbook B")
    result = list(csv.DictReader(io.StringIO(records_as_csv([selected]).decode("utf-8-sig"))))
    assert result == [{"record_type": "WORKBOOK", "workbook": "Workbook B", "dax_converted": "7"}]


def test_dashboard_never_renders_runwide_summary_or_deployment_gate():
    source = (Path(__file__).resolve().parents[1] / "app" / "results_app.py").read_text()
    assert "summary_totals" not in source
    assert "Run-wide migration results" not in source
    assert "Recorded deployment status" not in source
    assert 'recorded.get("workbook") == selected' not in source  # see dynamic row matching below
    assert 'r.get("workbook") == selected' in source
    assert 'objects["workbook"] == selected' in source


def test_dashboard_summary_uses_tables():
    source = (Path(__file__).resolve().parents[1] / "app" / "results_app.py").read_text()
    for title in ("Source Tableau inventory", "Power BI translation outcomes",
                  "DAX conversion and generation origin", "Visual generation origin",
                  "Technical verification and review"):
        assert title in source
    assert "show_table(pd.DataFrame" in source
