import sys
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import numerical_parity_validator as npv

ROWS = {"Orders": [
    {"Sales": "10", "Order Date": "2022-03-01", "Customer ID": "a"},
    {"Sales": "5", "Order Date": "2023-05-01", "Customer ID": "a"},
    {"Sales": "7", "Order Date": "2023-06-01", "Customer ID": "b"},
]}


class DaxSideTests(unittest.TestCase):
    """Hand-computed expectations for the DAX forms the evaluator supports."""

    def dax(self, expression):
        return npv.evaluate_dax_scalar(expression, ROWS, {}, {}, None)

    def test_plain_sum(self):
        result = self.dax("SUM('Orders'[Sales])")
        self.assertTrue(result.supported)
        self.assertEqual(result.value, Decimal(22))

    def test_year_filtered_sum_with_parameter_default_and_offset(self):
        # Parameter default 2023 with offset -1 selects 2022: only the 10 row.
        expr = ("CALCULATE(SUM('Orders'[Sales]), YEAR('Orders'[Order Date]) = "
                "SELECTEDVALUE('Parameter_Select_Year'[Value], 2023) - 1)")
        result = self.dax(expr)
        self.assertTrue(result.supported, result.reason)
        self.assertEqual(result.value, Decimal(10))

    def test_divide_of_two_aggregates_matches_hand_value(self):
        # ROWS Sales = 22; a second table is not needed here.  Sales/Sales = 1.
        result = self.dax("DIVIDE(SUM('Orders'[Sales]), SUM('Orders'[Sales]))")
        self.assertTrue(result.supported, result.reason)
        self.assertEqual(result.value, Decimal(1))

    def test_divide_by_zero_uses_the_alternative_value(self):
        result = self.dax("DIVIDE(SUM('Orders'[Sales]), 0, -1)")
        self.assertTrue(result.supported, result.reason)
        self.assertEqual(result.value, Decimal(-1))

    def test_divide_by_zero_without_alternative_is_not_evaluable(self):
        result = self.dax("DIVIDE(SUM('Orders'[Sales]), 0)")
        self.assertFalse(result.supported)
        self.assertEqual(result.reason, "DAX_DIVIDE_BY_ZERO_WITHOUT_ALTERNATIVE")

    def test_unsupported_form_is_reported_not_guessed(self):
        result = self.dax("DIVIDE(SUM('Orders'[Sales]), COUNTROWS('Orders'), 0) + ZN(1)")
        self.assertFalse(result.supported)
        self.assertIsNotNone(result.reason)


class VerdictTests(unittest.TestCase):
    def test_equal_values_without_review_flag_is_confirmed(self):
        v, reason = npv._verdict({"status": "MATCH"}, npv.EvalResult(True, Decimal(1)), npv.EvalResult(True, Decimal(1)))
        self.assertEqual((v, reason), ("CONFIRMED", "BOTH_SIDES_COMPUTED_AND_EQUAL"))

    def test_differing_values_is_mismatch(self):
        v, _ = npv._verdict({"status": "MISMATCH"}, npv.EvalResult(True, Decimal(1)), npv.EvalResult(True, Decimal(2)))
        self.assertEqual(v, "MISMATCH")

    def test_both_sides_computed_but_review_flagged_is_not_confirmed(self):
        v, _ = npv._verdict({"status": "REVIEW_REQUIRED"}, npv.EvalResult(True, Decimal(1)), npv.EvalResult(True, Decimal(1)))
        self.assertEqual(v, "MATCH_NEEDS_REVIEW")

    def test_missing_side_is_not_evaluable_with_the_side_named(self):
        v, reason = npv._verdict({"status": "REVIEW_REQUIRED"}, npv.EvalResult(False, reason="LOD_X"), npv.EvalResult(True, Decimal(1)))
        self.assertEqual(v, "NOT_EVALUABLE")
        self.assertEqual(reason, "TABLEAU:LOD_X")


if __name__ == "__main__":
    unittest.main()
