"""Evidence-based, no-double-count CSV regressions."""
from __future__ import annotations

import csv
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from complete_migration_csv import generate_for_run, workbook_record, detail_rows
from test_migration_summary import make_workbook, write


def test_run_csv_is_dynamic_and_conserves_provenance():
    with tempfile.TemporaryDirectory() as temp:
        run = Path(temp) / "output_123"
        for name in ("Alpha", "Beta"):
            folder = run / name
            make_workbook(folder)
            write(folder / "generation" / "dax_review_resolution.json", {
                "promoted_dax": [{"target_name": "Trusted", "method": "SAFE_SEMANTIC_RULE"}],
                "blocked_dax": []})
            # Only the three present calculations with model DAX may be attributed.
            d = __import__("json").loads((folder / "generation" / "dax_plan.json").read_text())
            d["workbooks"][0]["calculations"][1]["artifact_dax_method"] = "EXISTING_GENERATED_DAX"
            write(folder / "generation" / "dax_plan.json", d)
        path = generate_for_run(run)
        with path.open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        assert len(rows) == 3
        one, another, total = rows
        assert one["dax_ai_authored_python_promoted"] == "1"
        assert one["dax_ai_authored_confirmed"] == "1"
        assert one["dax_authorship_unrecorded"] == "1"
        assert one["dax_python_authored_confirmed"] == "0"
        assert int(one["dax_converted"]) == sum(int(one[k]) for k in (
            "dax_ai_authored_python_promoted", "dax_ai_authored_confirmed",
            "dax_authorship_unrecorded", "dax_python_authored_confirmed"))
        assert total["record_type"] == "TOTAL"
        assert total["tableau_worksheets"] == "6"
        assert total["dax_ai_authored_python_promoted"] == "2"
        assert (run / "migration_object_details.csv").is_file()
        assert (run / "Alpha" / "documentation" / "migration_complete_summary.csv").is_file()
        assert len(detail_rows(run / "Alpha")) == 7


def test_no_false_authorship_when_evidence_missing():
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp) / "run" / "Example"
        make_workbook(folder)
        record = workbook_record(folder)
        assert record["dax_converted"] == 3
        assert record["dax_authorship_unrecorded"] == 3
        assert record["visual_authorship_unrecorded"] == record["powerbi_native_worksheet_visuals"]
        assert record["source_evidence_status"] == "COMPLETE"
