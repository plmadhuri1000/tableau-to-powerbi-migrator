import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import dax_review_resolver as drr
from period_comparison import add_period_comparison_candidates, translate_period_aggregate

FIELDS = [
    {"target_table": "Orders", "target_column": "Order Date", "target_reference": "'Orders'[Order Date]"},
    {"target_table": "Orders", "target_column": "Sales", "target_reference": "'Orders'[Sales]"},
    {"target_table": "Orders", "target_column": "Customer ID", "target_reference": "'Orders'[Customer ID]"},
]
PARAMS = [{
    "source_parameter_id": "[Parameter 1]",
    "target_strategy": "POWER_BI_NUMERIC_PARAMETER",
    "target_binding_status": "PLANNED",
    "target_reference": "'Parameter_Select_Year'[Value]",
}]


class TranslationTests(unittest.TestCase):
    def test_sum_with_offset(self):
        dax = translate_period_aggregate(
            "SUM(IF YEAR([Order Date]) = [Parameters].[Parameter 1]-1 THEN [Sales] END)", FIELDS, PARAMS)
        self.assertEqual(
            dax,
            "CALCULATE(SUM('Orders'[Sales]), FILTER('Orders', YEAR('Orders'[Order Date]) = "
            "SELECTEDVALUE('Parameter_Select_Year'[Value]) - 1))",
        )

    def test_countd_maps_to_distinct_count_without_blanks(self):
        dax = translate_period_aggregate(
            "COUNTD(IF YEAR([Order Date]) = [Parameters].[Parameter 1] THEN [Customer ID] END)", FIELDS, PARAMS)
        self.assertTrue(dax.startswith("CALCULATE(DISTINCTCOUNTNOBLANK('Orders'[Customer ID])"))
        self.assertNotIn("- 0", dax)
        self.assertNotIn("+ 0", dax)

    def test_row_level_conditional_without_aggregate_is_not_translated(self):
        self.assertIsNone(translate_period_aggregate(
            "IF YEAR([Order Date]) = [Parameters].[Parameter 1]-1 THEN [Customer ID] END", FIELDS, PARAMS))

    def test_other_date_parts_and_non_numeric_parameters_are_not_translated(self):
        self.assertIsNone(translate_period_aggregate(
            "SUM(IF MONTH([Order Date]) = [Parameters].[Parameter 1] THEN [Sales] END)", FIELDS, PARAMS))
        text_param = [dict(PARAMS[0], target_strategy="POWER_BI_TEXT_SELECTOR")]
        self.assertIsNone(translate_period_aggregate(
            "SUM(IF YEAR([Order Date]) = [Parameters].[Parameter 1] THEN [Sales] END)", FIELDS, text_param))

    def test_unbound_or_ambiguous_references_are_not_translated(self):
        unbound = [dict(PARAMS[0], target_binding_status="NOT_PLANNED")]
        self.assertIsNone(translate_period_aggregate(
            "SUM(IF YEAR([Order Date]) = [Parameters].[Parameter 1] THEN [Sales] END)", FIELDS, unbound))
        ambiguous = FIELDS + [dict(FIELDS[1], target_table="Other")]
        self.assertIsNone(translate_period_aggregate(
            "SUM(IF YEAR([Order Date]) = [Parameters].[Parameter 1] THEN [Sales] END)", ambiguous, PARAMS))

    def test_candidate_is_promoted_by_the_existing_contextual_proof_gate(self):
        calc = {
            "target_name": "Prior Sales", "translation_status": "REVIEW_REQUIRED",
            "source_formula": "SUM(IF YEAR([Order Date]) = [Parameters].[Parameter 1]-1 THEN [Sales] END)",
            "referenced_fields": FIELDS, "referenced_parameters": PARAMS,
            "semantic_review_reasons": ["PARAMETER_DEPENDENT_IMPLEMENTATION"], "dependencies": [],
        }
        plan = {"workbooks": [{"calculations": [calc]}]}
        added = add_period_comparison_candidates(plan)
        self.assertEqual([a["target_name"] for a in added], ["Prior Sales"])
        safe, blockers, method = drr.safe_validated_candidate(calc, set())
        self.assertTrue(safe, blockers)
        self.assertEqual(method, "DETERMINISTIC_PROVEN_TABLEAU_TABLE_CALC")

    def test_generated_calculations_are_never_touched(self):
        calc = {"target_name": "x", "translation_status": "GENERATED", "dax_expression": "SUM('Orders'[Sales])",
                "source_formula": "SUM(IF YEAR([Order Date]) = [Parameters].[Parameter 1] THEN [Sales] END)",
                "referenced_fields": FIELDS, "referenced_parameters": PARAMS}
        self.assertEqual(add_period_comparison_candidates({"workbooks": [{"calculations": [calc]}]}), [])
        self.assertNotIn("candidate_dax_expression", calc)



if __name__ == "__main__":
    unittest.main()
