import csv
import tempfile
import unittest
from pathlib import Path

import summary_outputs as so


def _data(items=None, suggestions=None):
    return {
        "workbook": "demo",
        "run_id": "r1",
        "generated_at": "2026-01-01T00:00:00",
        "migrated": {
            "rates": {
                "objects_converted": (37, 56),
                "objects_trusted": (29, 56),
                "calc_verified": (1, 26),
                "visuals_suppressed": (7, 0),
            },
            "calculations": [
                {"name": "C1", "kind": "LOD", "status": "Not converted", "verified": False,
                 "runtime_verified": False, "used_on": [], "origin": "none"},
                {"name": "C2", "kind": "MEASURE", "status": "Converted", "verified": True,
                 "runtime_verified": False, "used_on": ["Sheet A"], "origin": "AI"},
            ],
            "worksheets": [
                {"name": "W1", "power_bi_type": "Table", "produced": "Generated",
                 "needs_review": False, "dropped": []},
            ],
        },
        "review": {
            "readiness": "BLOCKED",
            "gate": {"status": "BLOCKED"},
            "items": items if items is not None else [
                {"tier": "CHECKLIST", "issue_id": "B", "title": "t", "reason": "r",
                 "developer_action": "Check the legend. More text.", "affected_objects": [], "signed_off": False},
                {"tier": "BLOCKER", "issue_id": "A", "title": "t", "reason": "why",
                 "developer_action": "Fix the relationship. Then re-run.", "affected_objects": ["T1", "T2"],
                 "signed_off": False},
                {"tier": "MUST_REVIEW", "issue_id": "C", "title": "t", "reason": "r",
                 "developer_action": "Review it.", "affected_objects": [], "signed_off": True},
            ],
        },
        "review_suggestions": suggestions or [],
    }


class ActionTests(unittest.TestCase):
    def test_blockers_first_and_signed_off_removed(self):
        actions = so.build_actions(_data())
        self.assertEqual([a["issue"] for a in actions], ["A", "B"])
        self.assertEqual(actions[0]["priority"], 1)

    def test_suggestions_become_actions(self):
        data = _data(suggestions=[{"calculation": "Min/Max Sales", "method": "M", "axis": "x",
                                   "dax": "RETURN 1", "review_notes": ""}])
        issues = [a["issue"] for a in so.build_actions(data)]
        self.assertIn("REVIEW_ONLY_DAX_SUGGESTION", issues)

    def test_actions_csv_has_owner_and_status_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = so.write_actions_csv(_data(), Path(tmp) / "actions.csv")
            with path.open(encoding="utf-8-sig") as handle:
                rows = list(csv.DictReader(handle))
        self.assertEqual(list(rows[0].keys()), so.ACTION_HEADERS)
        self.assertEqual(rows[0]["status"], "open")
        self.assertEqual(rows[0]["owner"], "")


class SummaryMarkdownTests(unittest.TestCase):
    def test_headline_leads_and_has_caveat(self):
        text = so.render_summary_markdown(_data())
        self.assertLess(text.index("Status: BLOCKED"), text.index("Next steps"))
        self.assertIn("Converted does not mean correct", text)
        self.assertIn("Confirmed to match Tableau: 1 of 26", text)

    def test_next_steps_use_plain_titles_and_checks(self):
        data = _data()
        data["review"]["items"][1]["issue_id"] = "RELATIONSHIP_NOT_MIGRATED"
        text = so.render_summary_markdown(data)
        steps = text.split("## Next steps")[1].split("## Why review")[0]
        self.assertIn("A table link could not be created", steps)
        self.assertNotIn("RELATIONSHIP_NOT_MIGRATED", steps)
        self.assertNotIn("Fix the relationship", steps)


class ExcelTests(unittest.TestCase):
    def test_workbook_has_expected_sheets(self):
        try:
            from openpyxl import load_workbook
        except ImportError:
            self.skipTest("openpyxl not installed")
        with tempfile.TemporaryDirectory() as tmp:
            path = so.write_excel(_data(), Path(tmp) / "w.xlsx")
            wb = load_workbook(path)
        self.assertEqual(wb.sheetnames, ["Summary", "Actions", "Calculations", "Worksheets",
                                         "Review suggestions", "Glossary"])


if __name__ == "__main__":
    unittest.main()
