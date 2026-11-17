"""Source-grounded quantitative range filters on materialized measures."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from best_effort_artifact_builder import prepare_filter_for_artifact
from powerbi_artifact_generator import build_calculation_numeric_range_filter, visual_filter_config


def make_filter(lower=10, upper=20, **changes):
    source = {
        "filter_class": "quantitative", "included_values": "in-range",
        "minimum": lower, "maximum": upper, "target_strategy": "POWER_BI_ADVANCED_FILTER",
        "migration_status": "REVIEW_REQUIRED", "group_functions": [], "members": [],
        "binding": {"binding_kind": "CALCULATION", "source_field_id": "[Calc A]",
                    "source_calculation_id": "[Calc A]", "source_datatype": "real",
                    "binding_status": "REVIEW_REQUIRED"},
    }
    source.update(changes)
    return source


LOOKUP = {"calc a": {"source_calculation_id": "[Calc A]", "target_name": "Value A",
                     "dax_expression": "SUM('Orders'[Amount])"}}
SEMANTIC = {"calc_map": {"[Calc A]": {"name": "Value A", "table": "Measures",
                                       "translation_status": "GENERATED", "validation_status": "PASS"}}}


class CalculatedMeasureRangeTests(unittest.TestCase):
    def test_valid_range_emits_measure_between(self):
        prepared = prepare_filter_for_artifact(make_filter(7.5, 23.5), LOOKUP)
        self.assertTrue(prepared["artifact_generation_review_required"])
        self.assertEqual(prepared["migration_status"], "PLANNED")
        result = build_calculation_numeric_range_filter(prepared, SEMANTIC)
        self.assertEqual(result["field"]["Measure"]["Property"], "Value A")
        between = result["filter"]["Where"][0]["Condition"]["Between"]
        self.assertEqual(between["Expression"]["Measure"]["Property"], "Value A")
        self.assertEqual(between["LowerBound"]["Literal"]["Value"], "7.5D")
        self.assertEqual(between["UpperBound"]["Literal"]["Value"], "23.5D")

    def test_entire_visual_filter_is_retained(self):
        prepared = prepare_filter_for_artifact(make_filter(), LOOKUP)
        visual = {"source_visual_evidence": {"filters": [prepared]}}
        config = visual_filter_config(visual, SEMANTIC)
        self.assertEqual(len(config["filters"]), 1)

    def test_missing_calculation_does_not_drop_filter(self):
        self.assertIsNone(prepare_filter_for_artifact(make_filter(), {}))
        prepared = prepare_filter_for_artifact(make_filter(), LOOKUP)
        self.assertIsNone(visual_filter_config({"source_visual_evidence": {"filters": [prepared]}}, {"calc_map": {}}))

    def test_invalid_bounds_rejected(self):
        for lo, hi in [(20, 10), ("NaN", 2), (1, "Infinity"), (None, 2), (1, None), ("oops", 2)]:
            with self.subTest(lower=lo, upper=hi):
                self.assertIsNone(prepare_filter_for_artifact(make_filter(lo, hi), LOOKUP))

    def test_discrete_or_unverified_measure_rejected(self):
        field = make_filter()
        field["binding"]["source_datatype"] = "string"
        self.assertIsNone(prepare_filter_for_artifact(field, LOOKUP))
        prepared = prepare_filter_for_artifact(make_filter(), LOOKUP)
        bad = {"calc_map": {"[Calc A]": {"table": "Measures", "name": "Value A", "validation_status": "FAIL"}}}
        self.assertIsNone(build_calculation_numeric_range_filter(prepared, bad))

    def test_no_compound_set_or_multiple_members(self):
        self.assertIsNone(prepare_filter_for_artifact(make_filter(group_functions=["top"]), LOOKUP))
        self.assertIsNone(prepare_filter_for_artifact(make_filter(members=["x"]), LOOKUP))

if __name__ == "__main__":
    unittest.main()
