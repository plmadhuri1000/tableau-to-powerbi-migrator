"""Cross-stage source evidence and actual artifact accounting tests."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from visual_review_resolver import refresh_visual_calculation_evidence
from powerbi_artifact_generator import worksheet_emission_audit


class DaxEvidenceRefreshTests(unittest.TestCase):
    def test_current_review_rejection_supersedes_stale_generated_flag(self):
        calc = {"source_calculation_id": "[a]", "translation_status": "GENERATED", "dax_available": True}
        visual = {"target_context": {"calculations": [calc]}}
        state = refresh_visual_calculation_evidence(visual, {"[a]": {"translation_status": "REVIEW_REQUIRED", "dax_expression": None}})
        self.assertEqual(state["updated"], 1)
        self.assertFalse(calc["dax_available"])
        self.assertEqual(calc["translation_status"], "REVIEW_REQUIRED")

    def test_promoted_dax_reflected_only_when_valid(self):
        calc = {"source_calculation_id": "[a]", "translation_status": "REVIEW_REQUIRED", "dax_available": False}
        visual = {"target_context": {"calculations": [calc]}}
        refresh_visual_calculation_evidence(visual, {"[a]": {"translation_status": "GENERATED", "dax_expression": "SUM('T'[V])", "validation_status": "PASS"}})
        self.assertTrue(calc["dax_available"])
        self.assertEqual(calc["dax_expression"], "SUM('T'[V])")

    def test_review_suggestion_is_not_artifact_dax(self):
        calc = {"source_calculation_id": "[a]", "dax_available": True}
        visual = {"target_context": {"calculations": [calc]}}
        refresh_visual_calculation_evidence(visual, {"[a]": {"translation_status": "REVIEW_REQUIRED", "review_suggestion_dax_expression": "SUM(1)"}})
        self.assertFalse(calc["dax_available"])

    def test_unknown_calculation_preserved(self):
        calc = {"source_calculation_id": "[unmatched]", "dax_available": False}
        visual = {"target_context": {"calculations": [calc]}}
        result = refresh_visual_calculation_evidence(visual, {})
        self.assertEqual(result["unmatched"], 1)
        self.assertFalse(calc["dax_available"])


class EmissionAuditTests(unittest.TestCase):
    def test_native_preview_suppressed_and_other_components(self):
        plan = {"visuals": [
            {"visual_key": "one", "source_worksheet_name": "A", "status": "PLANNED"},
            {"visual_key": "two", "source_worksheet_name": "B", "status": "REVIEW_REQUIRED"},
            {"visual_key": "three", "source_worksheet_name": "C", "status": "PLANNED"},
        ]}
        result = {"worksheet_visual_keys_generated": ["one"], "worksheet_visual_preview_keys": ["two"],
                  "worksheet_visual_keys_suppressed": ["three"], "visuals": 7}
        audit = worksheet_emission_audit(plan, result, [{"code": "PLANNED_WORKSHEET_NOT_EMITTED", "visual_key": "three"}])
        self.assertEqual((audit["native_worksheet_visuals"], audit["review_previews"], audit["suppressed_worksheets"], audit["other_report_visuals"]), (1, 1, 1, 5))
        self.assertEqual(audit["worksheets"][2]["actual_status"], "SUPPRESSED")
        self.assertIn("PLANNED_WORKSHEET_NOT_EMITTED", audit["worksheets"][2]["reasons"])

    def test_rejects_missing_or_duplicate_outcomes(self):
        plan = {"visuals": [{"visual_key": "one"}, {"visual_key": "two"}]}
        with self.assertRaises(ValueError):
            worksheet_emission_audit(plan, {"worksheet_visual_keys_generated": ["one"]}, [])
        with self.assertRaises(ValueError):
            worksheet_emission_audit(plan, {"worksheet_visual_keys_generated": ["one"],
                "worksheet_visual_preview_keys": ["one"], "worksheet_visual_keys_suppressed": ["two"]}, [])

    def test_does_not_hardcode_source_fields(self):
        plan = {"visuals": [{"visual_key": "arbitrary-key", "source_worksheet_name": "Any Sheet", "status": "REVIEW_REQUIRED", "review_reasons": ["UNRESOLVED_BINDING"]}]}
        audit = worksheet_emission_audit(plan, {"worksheet_visual_keys_suppressed": ["arbitrary-key"]}, [])
        self.assertEqual(audit["worksheets"][0]["reasons"], ["UNRESOLVED_BINDING"])

if __name__ == "__main__":
    unittest.main()
