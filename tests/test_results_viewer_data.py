import tempfile
import unittest
from pathlib import Path

import pandas as pd

import results_viewer_data as rv

ROWS = [
    {"workbook": "demo", "section": "summary", "item": "Deployment gate", "kind": "gate",
     "status": "BLOCKED", "value": "BLOCKED", "detail": "1 blocker"},
    {"workbook": "demo", "section": "summary", "item": "Overall readiness", "kind": "readiness",
     "status": "", "value": "BLOCKED", "detail": ""},
    {"workbook": "demo", "section": "conversion", "item": "objects_converted", "kind": "percent",
     "status": "14 of 66", "value": "21.2%", "detail": "converted / total"},
    {"workbook": "demo", "section": "conversion", "item": "calc_verified", "kind": "percent",
     "status": "0 of 44", "value": "0.0%", "detail": "converted / total"},
    {"workbook": "demo", "section": "worksheet", "item": "W1", "kind": "worksheet",
     "status": "generated", "value": "Generated", "detail": "power bi type: Table"},
]


def _df():
    return pd.DataFrame(ROWS)


class ResultsViewerDataTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "20260101_000000"
        (self.root / "demo" / "documentation").mkdir(parents=True)
        (self.root / "demo" / "documentation" / "summary.md").write_text("# demo", encoding="utf-8")
        (self.root / "run_manifest.json").write_text("{}", encoding="utf-8")
        older = Path(self.tmp.name) / "20251231_000000"
        older.mkdir()
        (older / "run_manifest.json").write_text("{}", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_runs_newest_first(self):
        self.assertEqual(rv.list_runs(Path(self.tmp.name)), ["20260101_000000", "20251231_000000"])

    def test_workbooks_listed_when_summary_exists(self):
        self.assertEqual(rv.list_workbooks(self.root), ["demo"])

    def test_headline_figures_in_fixed_order(self):
        figures = rv.headline_figures(_df())
        self.assertEqual(figures[0]["label"], "Objects converted")
        self.assertEqual(figures[0]["value"], "21.2%")
        self.assertEqual(figures[3]["value"], "0.0%")

    def test_gate_and_readiness(self):
        info = rv.gate_status(_df())
        self.assertEqual(info["gate"], "BLOCKED")
        self.assertEqual(info["readiness"], "BLOCKED")

    def test_section_keeps_filled_columns(self):
        part = rv.section(_df(), "worksheet")
        self.assertIn("kind", part.columns)
        self.assertEqual(len(part), 1)

    def test_section_drops_blank_columns(self):
        df = pd.DataFrame([{"section": "x", "item": "a", "status": "", "value": "1"}])
        part = rv.section(df, "x")
        self.assertNotIn("status", part.columns)
        self.assertIn("value", part.columns)


if __name__ == "__main__":
    unittest.main()
