import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from dax_null_semantics import apply_tableau_count_semantics, coalesce_conditional_counts

LOSS = (
    "DIVIDE(CALCULATE(DISTINCTCOUNTNOBLANK('t'[Order ID]), FILTER('t', 't'[Amount] < 0)), "
    "DISTINCTCOUNTNOBLANK('t'[Order ID]))"
)


class CoalesceTests(unittest.TestCase):
    def test_conditional_count_numerator_is_wrapped(self):
        out, n = coalesce_conditional_counts(LOSS)
        self.assertEqual(n, 1)
        self.assertEqual(
            out,
            "DIVIDE((CALCULATE(DISTINCTCOUNTNOBLANK('t'[Order ID]), FILTER('t', 't'[Amount] < 0)) + 0), "
            "DISTINCTCOUNTNOBLANK('t'[Order ID]))",
        )

    def test_idempotent(self):
        once, _ = coalesce_conditional_counts(LOSS)
        twice, n = coalesce_conditional_counts(once)
        self.assertEqual(once, twice)
        self.assertEqual(n, 0)

    def test_non_count_calculate_and_plain_expressions_untouched(self):
        for text in ("CALCULATE(SUM('t'[Sales]), 't'[Region] = \"East\")", "SUM('t'[Sales])", "DIVIDE(1, 2)"):
            self.assertEqual(coalesce_conditional_counts(text), (text, 0))

    def test_parentheses_inside_strings_do_not_break_matching(self):
        text = "CALCULATE(COUNTROWS('t'), 't'[Name] = \"a)b\")"
        out, n = coalesce_conditional_counts(text)
        self.assertEqual(n, 1)
        self.assertEqual(out, "(CALCULATE(COUNTROWS('t'), 't'[Name] = \"a)b\") + 0)")

    def test_unbalanced_input_is_left_alone(self):
        text = "CALCULATE(COUNTROWS('t'"
        self.assertEqual(coalesce_conditional_counts(text), (text, 0))


class PlanTests(unittest.TestCase):
    def plan(self, formula, role="measure"):
        return {"workbooks": [{"calculations": [{
            "target_name": "X", "planned_target_object_type": role, "role": "measure", "source_formula": formula,
            "dax_expression": LOSS, "artifact_dax_expression": LOSS,
        }]}]}

    def test_only_count_based_measures_are_changed(self):
        plan = self.plan("COUNTD(IF [Amount] < 0 THEN [Order ID] END) / COUNTD([Order ID])")
        applied = apply_tableau_count_semantics(plan)
        self.assertEqual(applied[0]["target_name"], "X")
        calc = plan["workbooks"][0]["calculations"][0]
        self.assertIn("+ 0)", calc["dax_expression"])
        self.assertIn("+ 0)", calc["artifact_dax_expression"])

        untouched = self.plan("SUM([Amount]) / SUM([Sales])")
        self.assertEqual(apply_tableau_count_semantics(untouched), [])
        self.assertNotIn("+ 0)", untouched["workbooks"][0]["calculations"][0]["dax_expression"])

        column = self.plan("COUNTD([Order ID])", role="calculated_column")
        self.assertEqual(apply_tableau_count_semantics(column), [])

    def test_real_plan_record_shape(self):
        # Field names copied from a real dax_plan.json calculation record.
        plan = {"workbooks": [{"calculations": [{
            "target_name": "Flagged Share", "role": "measure", "planned_target_object_type": "measure",
            "source_formula": "COUNTD(IF [Amount] < 0 THEN [Order ID] END) / COUNTD([Order ID])",
            "dax_expression": LOSS, "artifact_dax_expression": LOSS, "candidate_dax_expression": None,
        }]}]}
        self.assertEqual(len(apply_tableau_count_semantics(plan)), 1)


if __name__ == "__main__":
    unittest.main()
