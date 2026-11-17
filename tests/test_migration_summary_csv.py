import csv
import io
import unittest

import migration_summary as ms


def _data():
    return {
        "workbook": "demo",
        "run_id": "r1",
        "generated_at": "2026-01-01T00:00:00",
        "tableau": {
            "input_file": "demo.twbx",
            "tableau_version": "2024.1",
            "complexity": {"classification": "AMBER", "overall_score": 2.5},
            "data_sources": [{"name": "ds", "physical_tables": ["T1"], "fields": 4}],
            "relationships": 1,
            "hyper_extracts": 0,
            "calculations": [{"kind": "CALCULATED"}],
            "parameters": 0,
            "worksheets": [{"name": "W1"}, {"name": "W2"}],
            "dashboards": [],
        },
        "migrated": {
            "rates": {"tables": (1, 1), "calc_converted": (0, 1)},
            "model": {"tables": 2, "physical_columns": 4},
            "report": {"visuals_generated": 1},
            "calculations": [
                {"name": "C1", "kind": "CALCULATED", "status": "Not converted",
                 "origin": "none", "decided_by": "-", "verified": False,
                 "runtime_verified": False, "used_on": [], "note": "-"}
            ],
            "worksheets": [
                {"name": "W1", "power_bi_type": "Table", "produced": "Generated",
                 "needs_review": False, "dropped": [], "background_removed": 0},
                {"name": "W2", "power_bi_type": "Bar", "produced": "Suppressed",
                 "needs_review": False, "dropped": ["text colour"], "background_removed": 0},
            ],
        },
        "review": {
            "readiness": "BLOCKED",
            "gate": {"status": "BLOCKED", "blocker_count": 1, "must_review_count": 0,
                     "checklist_count": 0, "signed_off_count": 0},
            "items": [{"tier": "BLOCKER", "issue_id": "X", "title": "Fix it",
                       "reason": "why", "developer_action": "do", "signed_off": False}],
        },
    }


class SummaryCsvTests(unittest.TestCase):
    def _rows(self):
        return list(csv.DictReader(io.StringIO(ms.render_csv(_data()))))

    def test_header_and_sections(self):
        rows = self._rows()
        self.assertEqual(list(rows[0].keys()), ms.CSV_COLUMNS)
        sections = {r["section"] for r in rows}
        self.assertTrue({"summary", "conversion", "tableau", "model", "calculation",
                         "worksheet", "review"} <= sections)

    def test_worksheet_status_reflects_production(self):
        statuses = {r["item"]: r["status"] for r in self._rows() if r["section"] == "worksheet"}
        self.assertEqual(statuses, {"W1": "generated", "W2": "suppressed"})

    def test_gate_and_conversion_values(self):
        rows = self._rows()
        gate = next(r for r in rows if r["item"] == "Deployment gate")
        self.assertEqual(gate["status"], "BLOCKED")
        conv = next(r for r in rows if r["section"] == "conversion" and r["item"] == "calc_converted")
        self.assertEqual(conv["value"], "0.0%")


if __name__ == "__main__":
    unittest.main()
