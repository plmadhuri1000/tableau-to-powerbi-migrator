"""Review-gated DAX can be recovered only with exact COUNTD semantics."""
import copy
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from powerbi_artifact_generator import validated_review_measure_candidate


def candidate():
    return {
        "planned_target_object_type": "REVIEW_REQUIRED",
        "role": "measure", "target_table": None,
        "artifact_dax_available": True,
        "artifact_semantic_review_required": False,
        "translation_status": "GENERATED", "validation_status": "PASS",
        "structural_validation_status": "PASS", "semantic_validation_status": "PASS",
        "review_resolution": {"status": "PROMOTED_TO_GENERATED"},
        "source_formula": "COUNTD([abc])/COUNTD([xyz])",
        "artifact_dax_expression": "DIVIDE(DISTINCTCOUNT('T'[abc]), DISTINCTCOUNT('T'[xyz]))",
        "referenced_fields": [
            {"source_field_id": "[abc]", "target_reference": "'T'[abc]", "mapping_status": "PLANNED"},
            {"source_field_id": "[xyz]", "target_reference": "'T'[xyz]", "mapping_status": "PLANNED"},
        ],
    }


class ExactCountdReviewMeasureRecovery(unittest.TestCase):
    def test_recovers_exact_countd_ratio_and_excludes_blanks(self):
        out = validated_review_measure_candidate(candidate())
        self.assertEqual(out["planned_target_object_type"], "MEASURE")
        self.assertEqual(out["dax_expression"],
                         "DIVIDE(DISTINCTCOUNTNOBLANK('T'[abc]), DISTINCTCOUNTNOBLANK('T'[xyz]))")

    def test_rejects_if_source_and_dax_field_order_differ(self):
        c = candidate()
        c["artifact_dax_expression"] = "DIVIDE(DISTINCTCOUNT('T'[xyz]), DISTINCTCOUNT('T'[abc]))"
        self.assertIsNone(validated_review_measure_candidate(c))

    def test_rejects_partial_validation(self):
        for key, value in [("semantic_validation_status", "REVIEW_REQUIRED"),
                           ("artifact_semantic_review_required", True),
                           ("artifact_dax_available", False),
                           ("role", "dimension"),
                           ("target_table", "T")]:
            c = candidate()
            c[key] = value
            with self.subTest(key=key):
                self.assertIsNone(validated_review_measure_candidate(c))

    def test_rejects_non_exact_calculation_and_non_countd_dax(self):
        for source in ["COUNTD([abc]) + COUNTD([xyz])", "COUNTD([abc])/COUNT([xyz])",
                       "SUM([abc])/SUM([xyz])", "COUNTD([abc])/COUNTD([xyz]) + 1"]:
            c = candidate()
            c["source_formula"] = source
            with self.subTest(source=source):
                self.assertIsNone(validated_review_measure_candidate(c))
        c = candidate()
        c["artifact_dax_expression"] = "DIVIDE(COUNT('T'[abc]), COUNT('T'[xyz]))"
        self.assertIsNone(validated_review_measure_candidate(c))

    def test_rejects_unverified_physical_field(self):
        c = candidate()
        c["referenced_fields"][0]["mapping_status"] = "REVIEW_REQUIRED"
        self.assertIsNone(validated_review_measure_candidate(c))

    def test_no_mutation(self):
        c = candidate()
        snapshot = copy.deepcopy(c)
        validated_review_measure_candidate(c)
        self.assertEqual(c, snapshot)


if __name__ == "__main__":
    unittest.main()
