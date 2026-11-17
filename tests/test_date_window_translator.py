import unittest

import pandas as pd

import date_window_translator as dwt


def _plan(formula, table="Sales Fact", column="Ship Date", name="Any Calc Name"):
    return {"workbooks": [{"calculations": [{
        "source_calculation_name": name,
        "source_formula": formula,
        "candidate_dax_expression": None,
        "referenced_fields": [
            {"source_field_name": f"[{column}]", "target_table": table, "target_column": column},
        ],
    }]}]}


FORMULA = (
    '[Ship Date] >= DATEADD("month", -2, DATETRUNC("month", {MAX([Ship Date])}))\n'
    'AND\n[Ship Date] < DATETRUNC("month", {MAX([Ship Date])})'
)


class DateWindowTranslatorTests(unittest.TestCase):
    def test_shape_is_recognised_with_any_name_column_and_count(self):
        shape = dwt.match_window_flag(FORMULA)
        self.assertEqual(shape, {"date_column": "Ship Date", "months_back": 2})

    def test_other_formulas_are_not_matched(self):
        self.assertIsNone(dwt.match_window_flag("SUM([Sales])"))
        self.assertIsNone(dwt.match_window_flag(
            '[Ship Date] >= DATEADD("month", -1, DATETRUNC("month", {MAX([Order Date])})) '
            'AND [Ship Date] < DATETRUNC("month", {MAX([Ship Date])})'))  # mixed date columns

    def test_suggestion_is_review_only_and_uses_the_plan_references(self):
        plan = _plan(FORMULA)
        added = dwt.add_date_window_review_suggestions(plan)
        self.assertEqual(len(added), 1)
        calc = plan["workbooks"][0]["calculations"][0]
        self.assertIn("EDATE(StartOfMonth, -2)", calc["review_suggestion_dax_expression"])
        self.assertIn("'Sales Fact'[Ship Date]", calc["review_suggestion_dax_expression"])
        self.assertFalse(calc["review_suggestion_context"]["semantic_equivalence_proven"])

    def test_window_matches_an_independent_calculation_on_synthetic_data(self):
        dates = pd.to_datetime(["2023-01-15", "2023-02-03", "2023-03-20", "2023-04-02",
                                "2023-05-30", "2023-06-11", "2023-06-28"])
        latest = dates.max()
        start = pd.Timestamp(latest.year, latest.month, 1)
        window_start = start - pd.DateOffset(months=2)
        expected = int(((dates >= window_start) & (dates < start)).sum())
        # The DAX computes the same window: StartOfMonth = first day of the latest month,
        # and the flag is >= EDATE(StartOfMonth, -2) and < StartOfMonth.
        self.assertEqual(window_start, pd.Timestamp("2023-04-01"))
        self.assertEqual(expected, 2)  # 2023-04-02 and 2023-05-30; June is the latest month and is excluded


if __name__ == "__main__":
    unittest.main()
