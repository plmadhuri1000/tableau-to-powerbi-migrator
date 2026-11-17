import sys
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tableau_aggregate_eval import evaluate_grand_total as evaluate

ROWS = [
    {"Sales": "10", "Quantity": "2", "Profit": "-3", "Order Date": "2022-03-01", "Customer ID": "a", "Order ID": "1"},
    {"Sales": "5", "Quantity": "1", "Profit": "4", "Order Date": "2023-05-01", "Customer ID": "a", "Order ID": "2"},
    {"Sales": "7", "Quantity": "4", "Profit": "1", "Order Date": "2023-06-01", "Customer ID": "b", "Order ID": "2"},
]
COLS = {"Sales", "Quantity", "Profit", "Order Date", "Customer ID", "Order ID"}


class AggregateEvaluatorTests(unittest.TestCase):
    def test_ratio_of_aggregates(self):
        value, reason = evaluate("SUM([Sales])/SUM([Quantity])", ROWS, COLS, {})
        self.assertIsNone(reason)
        self.assertAlmostEqual(float(value), 22 / 7, places=9)

    def test_distinct_count_with_parameter_offset(self):
        value, _ = evaluate("COUNTD(IF YEAR([Order Date]) = [Parameters].[P]-1 THEN [Customer ID] END)", ROWS, COLS, {"P": 2023})
        self.assertEqual(value, Decimal(1))

    def test_conditional_sum_with_else(self):
        value, _ = evaluate("SUM(IF YEAR([Order Date]) = 2023 THEN [Sales] ELSE 0 END)", ROWS, COLS, {})
        self.assertEqual(value, Decimal(12))

    def test_conditional_sum_without_else_ignores_non_matching_rows(self):
        value, _ = evaluate("SUM(IF [Profit] < 0 THEN [Profit] END)", ROWS, COLS, {})
        self.assertEqual(value, Decimal(-3))

    def test_product_inside_aggregate(self):
        value, _ = evaluate("SUM([Sales] * [Quantity])", ROWS, COLS, {})
        self.assertEqual(value, Decimal(10 * 2 + 5 * 1 + 7 * 4))

    def test_unsupported_formulas_are_refused_with_a_reason(self):
        for formula, reason_prefix in [
            ("WINDOW_MAX(SUM([Sales]))", "UNSUPPORTED"),
            ("{FIXED [Customer ID] : SUM([Sales])}", "LOD_DIMENSIONAL_SCOPE"),
            ("SUM([Not A Column])", "FIELD_NOT_IN_TABLE"),
            ("SUM([Sales]) * [Parameters].[Missing]", "NOT_A_PURE_AGGREGATE_FORMULA"),
            ("SUM([Sales]) +", "UNEXPECTED"),
        ]:
            value, reason = evaluate(formula, ROWS, COLS, {})
            self.assertIsNone(value, formula)
            self.assertTrue(str(reason).startswith(reason_prefix), (formula, reason))

    def test_grand_total_lod_forms_match_hand_computed_values(self):
        # Hand-computed on ROWS: Sales = 10 + 5 + 7 = 22.
        value, reason = evaluate("{SUM([Sales])}", ROWS, COLS, {})
        self.assertIsNone(reason)
        self.assertEqual(value, Decimal(22))
        value, reason = evaluate("{FIXED : SUM([Sales])}", ROWS, COLS, {})
        self.assertIsNone(reason)
        self.assertEqual(value, Decimal(22))

    def test_lod_inside_a_row_expression_is_refused(self):
        value, reason = evaluate("SUM({FIXED : SUM([Sales])} * [Quantity])", ROWS, COLS, {})
        self.assertIsNone(value)
        self.assertEqual(reason, "LOD_INSIDE_ROW_EXPRESSION_NOT_SUPPORTED")

    def test_no_rows_is_reported_not_zero(self):
        value, reason = evaluate("SUM([Sales])", [], COLS, {})
        self.assertIsNone(value)
        self.assertEqual(reason, "NO_DATA_ROWS")


if __name__ == "__main__":
    unittest.main()
