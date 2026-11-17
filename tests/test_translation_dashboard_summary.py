import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from dashboard_support import translation_totals, translation_worksheet_rows

class TranslationDashboardSummaryTests(unittest.TestCase):
    def setUp(self):
        self.overview = {"worksheets": [
            {"name": "A", "power_bi_type": "barChart", "produced": "generated"},
            {"name": "B", "power_bi_type": "lineChart", "dropped": ["WINDOW_MAX unresolved"]},
            {"name": "C", "power_bi_type": "card"},
        ]}

    def test_verified_emission_is_used_instead_of_planned_status(self):
        artifact = {"worksheet_outcomes": [
            {"source_worksheet_name": "A", "actual_status": "SUPPRESSED", "reasons": ["FILTER_UNSUPPORTED"]},
            {"source_worksheet_name": "B", "actual_status": "REVIEW_PREVIEW", "reasons": ["WINDOW_MAX"]},
            {"source_worksheet_name": "C", "actual_status": "NATIVE"},
        ]}
        rows = translation_worksheet_rows(self.overview, artifact)
        self.assertEqual([r["Translation status"] for r in rows],
                         ["Not translated", "Review required", "Translated"])
        self.assertIn("FILTER_UNSUPPORTED", rows[0]["Reason"])
        self.assertEqual(translation_totals(rows), {"total": 3, "translated": 1, "review": 1,
                                                      "not_translated": 1, "not_verified": 0})

    def test_missing_audit_never_counts_generated_plans_as_native(self):
        rows = translation_worksheet_rows(self.overview, {"native": 2, "available": True})
        self.assertTrue(all(r["Translation status"] == "Not verified" for r in rows))
        self.assertEqual(translation_totals(rows)["translated"], 0)

    def test_ambiguous_source_name_is_not_guessed(self):
        artifact = {"worksheet_outcomes": [
            {"source_worksheet_name": "A", "actual_status": "NATIVE"},
            {"source_worksheet_name": "A", "actual_status": "SUPPRESSED"}]}
        rows = translation_worksheet_rows(self.overview, artifact)
        self.assertEqual(rows[0]["Translation status"], "Not verified")

    def test_omitted_reasons_are_neutral(self):
        artifact = {"worksheet_outcomes": [
            {"source_worksheet_name": "A", "actual_status": "REVIEW_PREVIEW"},
        ]}
        rows = translation_worksheet_rows(self.overview, artifact)
        self.assertEqual(rows[0]["Reason"], "Preview requires validation")

if __name__ == "__main__": unittest.main()
