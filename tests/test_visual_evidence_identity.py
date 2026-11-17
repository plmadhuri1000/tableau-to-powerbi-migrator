import unittest
from src.visual_review_resolver import (
    calculation_explicitly_referenced, calculation_is_axis_scaffold, role_counts
)

class VisualEvidenceIdentityTests(unittest.TestCase):
    def test_calculation_1_does_not_match_calculation_10(self):
        visual = {"source_visual_evidence": {"rows": "[source].[usr:Calculation_10:qk]"}}
        calc = {"source_calculation_id": "[Calculation_1]", "source_calculation_name": "Metric One"}
        self.assertFalse(calculation_explicitly_referenced(visual, calc))

    def test_actual_tableau_token_is_detected(self):
        visual = {"source_visual_evidence": {"rows": "[source].[win:usr:Calculation_1:qk]"}}
        calc = {"source_calculation_id": "[Calculation_1]", "source_calculation_name": "Metric One"}
        self.assertTrue(calculation_explicitly_referenced(visual, calc))

    def test_numeric_dimension_does_not_become_measure(self):
        visual = {"target_context": {"fields": [
            {"source_role": "dimension", "source_datatype": "integer"}
        ]}}
        self.assertEqual(role_counts(visual), {"dimensions": 1, "measures": 0})

    def test_scaffold_must_match_exact_axis_token(self):
        visual = {"source_visual_evidence": {"rows": "[source].[usr:Calculation_10:qk]"}}
        calc = {"source_calculation_id": "[Calculation_1]", "source_formula": "MIN(0)"}
        self.assertFalse(calculation_is_axis_scaffold(visual, calc))

if __name__ == '__main__': unittest.main()
