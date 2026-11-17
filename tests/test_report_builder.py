import tempfile
import unittest
from pathlib import Path

import report_builder as rb

LOG = """[8/20] Data Model Agent
  State : planning in progress...
Calculation batch [KPI] (10 calculations) AI attempt 1/2 failed after 35.07s: ValueError: Calculation decision is missing: status
[9/20] DAX Agent
  waiting for AI (DAX, copilot): 60 s elapsed
DAX AI request failed: attempt=1/2 elapsed=36.31s type=ValueError error=DAX Translation Agent returned invalid JSON: Extra data
"""


class ProgressTests(unittest.TestCase):
    def test_current_stage_and_completed_count(self):
        p = rb.parse_progress(LOG)
        self.assertEqual(p["current"], 9)
        self.assertEqual(p["completed"], 8)
        self.assertEqual(p["current_name"], "DAX Agent")
        states = {s["number"]: s["state"] for s in p["stages"]}
        self.assertEqual(states, {8: "done", 9: "running"})

    def test_empty_log_is_not_started(self):
        self.assertEqual(rb.parse_progress("")["current_name"], "Not started")


class ErrorExplanationTests(unittest.TestCase):
    def test_known_errors_get_plain_explanations(self):
        self.assertEqual(rb.explain_error("503 UNAVAILABLE high demand")["title"], "The AI service is busy")
        self.assertEqual(rb.explain_error("invalid JSON: Extra data")["title"], "The AI reply was not in the expected format")
        self.assertEqual(rb.explain_error("D130: TABLEAU_SYNTAX_REMAINS")["title"], "A formula still contains Tableau syntax")

    def test_unknown_error_is_still_reported(self):
        self.assertEqual(rb.explain_error("something odd")["title"], "Unexpected error")

    def test_log_errors_keep_their_stage(self):
        errors = rb.errors_from_log(LOG)
        self.assertTrue(errors)
        self.assertTrue(all(e["stage"] in ("Data Model Agent", "DAX Agent") for e in errors))


class ConversionTests(unittest.TestCase):
    def test_percentages_and_zero_totals(self):
        overview = {"calculations": [{"status": "Converted - trusted"}, {"status": "Not converted"}],
                    "worksheets_total": 4, "worksheets_generated": 1,
                    "dashboards": [{"worksheets_total": 2, "worksheets_created": 2}]}
        rows = {r["measure"]: r for r in rb.conversion(overview)}
        self.assertEqual(rows["Worksheets created"]["percent"], 25.0)
        self.assertEqual(rows["Calculations checked against Tableau"]["percent"], 0.0)
        empty = {r["measure"]: r for r in rb.conversion({})}
        self.assertIsNone(empty["Worksheets created"]["percent"])


class LogMatchingTests(unittest.TestCase):
    def test_logs_started_within_two_minutes_are_matched(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "run_20261103_075845.log").write_text("x", encoding="utf-8")
            (out / "run_20261103_090000.log").write_text("y", encoding="utf-8")
            found = [p.name for p in rb.logs_for_run(out, "20261103_075843")]
            self.assertEqual(found, ["run_20261103_075845.log"])


if __name__ == "__main__":
    unittest.main()
