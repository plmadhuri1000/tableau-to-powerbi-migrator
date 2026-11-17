"""Cross-source aliases must not be misinterpreted as same-table period ratios."""
import unittest
from copy import deepcopy
from src.period_comparison import translate_period_sum_per_distinct


def child(arg, table="Orders", date_table="Orders", parameter="'Parameter_Year'[Value]"):
    return {
        "source_formula": f"IF YEAR([Order Date]) = [Parameters].[Year] THEN [{arg}] END",
        "referenced_fields": [
            {"target_column": "Order Date", "target_table": date_table,
             "target_reference": f"'{date_table}'[Order Date]"},
            {"target_column": arg, "target_table": table,
             "target_reference": f"'{table}'[{arg}]"},
        ],
        "referenced_parameters": [
            {"source_parameter_id": "[Year]", "target_binding_status": "PLANNED",
             "target_strategy": "POWER_BI_NUMERIC_PARAMETER", "target_reference": parameter},
        ],
    }


class PeriodRatioBindingSafetyTests(unittest.TestCase):
    def setUp(self):
        self.calc = {"source_formula": "SUM([Sales Row]) / COUNTD([Customer Row])"}
        self.children = {"[Sales Row]": child("Sales"), "[Customer Row]": child("Customer ID")}

    def test_matching_table_and_parameter(self):
        self.assertIsNotNone(translate_period_sum_per_distinct(self.calc, self.children))

    def test_reject_same_alias_different_physical_table(self):
        other = deepcopy(self.children)
        other["[Customer Row]"] = child("Customer ID", "Customers", "Customers")
        self.assertIsNone(translate_period_sum_per_distinct(self.calc, other))

    def test_reject_same_parameter_name_different_target_binding(self):
        other = deepcopy(self.children)
        other["[Customer Row]"]["referenced_parameters"][0]["target_reference"] = "'Parameter_Other'[Value]"
        self.assertIsNone(translate_period_sum_per_distinct(self.calc, other))

    def test_reject_unplanned_parameter(self):
        other = deepcopy(self.children)
        other["[Customer Row]"]["referenced_parameters"][0]["target_binding_status"] = "REVIEW_REQUIRED"
        self.assertIsNone(translate_period_sum_per_distinct(self.calc, other))


if __name__ == "__main__":
    unittest.main()
