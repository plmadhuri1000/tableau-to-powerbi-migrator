import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from unsafe_dax_guard import close_over_unavailable_dependencies, is_dimension_switch, mark_unsafe_calculations, reads_data_column_as_single_value


class DependencyClosureTests(unittest.TestCase):
    def test_column_reference_with_the_same_name_is_not_a_calculation_reference(self):
        calcs = [
            {"target_name": "Profit", "planned_target_object_type": "MEASURE", "dax_expression": None, "artifact_dax_expression": None},
            {"target_name": "Margin", "planned_target_object_type": "MEASURE", "dax_expression": None,
             "artifact_dax_expression": "DIVIDE(SUM('Orders'[Profit]), SUM('Orders'[Sales]))"},
        ]
        unavailable = close_over_unavailable_dependencies(calcs)
        self.assertEqual(unavailable, {"Profit"})
        self.assertNotEqual(calcs[1].get("artifact_dax_available"), False)

    def test_bare_reference_to_an_unavailable_calculation_is_followed(self):
        calcs = [
            {"target_name": "Base", "planned_target_object_type": "MEASURE", "dax_expression": None, "artifact_dax_expression": None},
            {"target_name": "Derived", "planned_target_object_type": "MEASURE", "dax_expression": None,
             "artifact_dax_expression": "[Base] * 2"},
        ]
        unavailable = close_over_unavailable_dependencies(calcs)
        self.assertIn("Derived", unavailable)
        self.assertEqual(calcs[1]["artifact_dax_available"], False)


class ParameterTextTests(unittest.TestCase):
    def test_spaced_parameter_reference_is_removed(self):
        from unsafe_dax_guard import strip_parameter_references
        self.assertEqual(strip_parameter_references("< [Parameters].[Parameter 1] > Profit"), "Profit")

    def test_unspaced_parameter_reference_is_removed(self):
        from unsafe_dax_guard import strip_parameter_references
        self.assertEqual(strip_parameter_references("<[Parameters].[Parameter 1]> Sales"), "Sales")


class DimensionSwitchTests(unittest.TestCase):
    def test_measure_switch_is_not_withheld_as_dimension_switch(self):
        self.assertFalse(is_dimension_switch("CASE [Parameters].[M] WHEN 'a' THEN SUM([Sales]) WHEN 'b' THEN SUM([Profit]) END"))


if __name__ == "__main__":
    unittest.main()


class SplitRunTests(unittest.TestCase):
    def test_reference_split_across_text_runs_is_removed(self):
        import json, tempfile
        from unsafe_dax_guard import clean_report_json_strings
        paragraph = {"textRuns": [{"value": "<"}, {"value": "[Parameters].[Parameter 1]"}, {"value": "> Sales"}]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "text.json"
            path.write_text(json.dumps({"visual": {"visualType": "textbox", "objects": {"general": [
                {"properties": {"paragraphs": [paragraph]}}]}}}), encoding="utf-8")
            self.assertEqual(clean_report_json_strings(Path(tmp)), 1)
            cleaned = json.loads(path.read_text(encoding="utf-8"))
            runs = cleaned["visual"]["objects"]["general"][0]["properties"]["paragraphs"][0]["textRuns"]
            self.assertEqual([r["value"] for r in runs], ["Sales"])


class SingleValueGuardTests(unittest.TestCase):
    def test_selectedvalue_on_a_data_column_is_detected(self):
        self.assertTrue(reads_data_column_as_single_value("SELECTEDVALUE('Orders'[Customer ID])"))

    def test_selectedvalue_on_a_parameter_table_is_not_flagged(self):
        self.assertFalse(reads_data_column_as_single_value("SELECTEDVALUE('Parameter_Select_Year'[Value], 2023)"))

    def test_unsafe_measure_is_withheld_and_recorded(self):
        calcs = [{"target_name": "Customer Count",
                  "artifact_dax_expression": "IF(YEAR(SELECTEDVALUE('Orders'[Order Date])) = 2023, SELECTEDVALUE('Orders'[Customer ID]))"}]
        removed = mark_unsafe_calculations(calcs)
        self.assertEqual(removed[0]["target_name"], "Customer Count")
        self.assertIsNone(calcs[0]["artifact_dax_expression"])
        self.assertFalse(calcs[0]["artifact_dax_available"])
