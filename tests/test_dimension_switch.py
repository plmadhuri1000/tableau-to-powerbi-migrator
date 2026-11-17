import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from unsafe_dax_guard import is_dimension_switch


class DimensionSwitchTests(unittest.TestCase):
    def test_case_on_parameter_returning_different_fields_is_a_dimension_switch(self):
        formula = "CASE [Parameters].[Pick] WHEN 'Region' THEN [Region] WHEN 'Category' THEN [Category] END"
        self.assertTrue(is_dimension_switch(formula))

    def test_case_on_parameter_returning_different_measures_is_not_a_dimension_switch(self):
        formula = "CASE [Parameters].[Metric] WHEN 'Sales' THEN SUM([Sales]) WHEN 'Profit' THEN SUM([Profit]) END"
        self.assertFalse(is_dimension_switch(formula))

    def test_plain_calculation_is_not_a_dimension_switch(self):
        self.assertFalse(is_dimension_switch("SUM([Sales]) / SUM([Quantity])"))
        self.assertFalse(is_dimension_switch(None))

    def test_calculation_references_do_not_count_as_data_fields(self):
        formula = "CASE [Parameters].[P] WHEN 'a' THEN [Calculation_1] WHEN 'b' THEN [Calculation_2] END"
        self.assertFalse(is_dimension_switch(formula))


if __name__ == "__main__":
    unittest.main()
