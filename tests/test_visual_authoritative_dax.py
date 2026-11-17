import unittest
from src.visual_review_resolver import check_calculation_bindings, dax_calculation_lookup


class AuthoritativeDaxBindingTests(unittest.TestCase):
    def _visual(self, status="REVIEW_REQUIRED"):
        return {
            "source_visual_evidence": {"rows": "[calc-1]"},
            "target_context": {"calculations": [{
                "source_calculation_id": "calc-1",
                "source_calculation_name": "Profit Ratio",
                "translation_status": status,
                "dax_available": status == "GENERATED",
            }]}
        }

    def test_current_generated_dax_replaces_stale_visual_snapshot(self):
        record = {"source_calculation_id": "calc-1", "source_calculation_name": "Profit Ratio",
                  "translation_status": "GENERATED", "dax_expression": "DIVIDE([Profit], [Sales])",
                  "validation_status": "PASS"}
        blockers = check_calculation_bindings(self._visual(), dax_calculation_lookup({"calculations": [record]}))
        self.assertFalse(any("CALCULATION_NOT_MATERIALIZABLE" in b for b in blockers), blockers)
        self.assertEqual(blockers, [])

    def test_current_review_status_overrides_stale_generated_snapshot(self):
        record = {"source_calculation_id": "calc-1", "source_calculation_name": "Profit Ratio",
                  "translation_status": "REVIEW_REQUIRED", "dax_expression": "", "artifact_dax_available": False}
        blockers = check_calculation_bindings(self._visual("GENERATED"), dax_calculation_lookup({"calculations": [record]}))
        self.assertTrue(any("CALCULATION_NOT_MATERIALIZABLE" in b for b in blockers), blockers)

    def test_missing_current_record_does_not_invent_dax(self):
        blockers = check_calculation_bindings(self._visual(), {})
        self.assertTrue(any("CALCULATION_NOT_MATERIALIZABLE" in b for b in blockers), blockers)

if __name__ == '__main__':
    unittest.main()
