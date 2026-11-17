"""Aggregate-level parameter CASE translation must not silently change Tableau semantics."""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from visual_aggregate_recovery import _translate_parameter_case_aggregate


class ParameterCaseAggregationTests(unittest.TestCase):
    def setUp(self):
        self.child = {
            'source_data_source_id': 'source-one',
            'source_formula': '''CASE [Parameters].[Choose Field]
WHEN "Revenue" THEN [amount]
WHEN 'Costs' THEN [cost]
END''',
            'referenced_fields': [
                dict(source_id='source-one', source_field_id=f'[{name}]', target_table='Fact',
                     target_column=name, mapping_status='PLANNED', source_datatype='real')
                for name in ('amount', 'cost')
            ],
            'referenced_parameters': [dict(source_parameter_id='[Choose Field]',
                  target_strategy='POWER_BI_TEXT_SELECTOR', target_binding_status='PLANNED',
                  allowed_values=['Revenue', 'Costs'], default_value='Revenue',
                  selected_value_expression='SELECTEDVALUE(\'Choice\'[Value], "Revenue")')],
        }

    def test_sum_has_a_complete_source_bound_switch(self):
        dax = _translate_parameter_case_aggregate(self.child, 'sum')
        self.assertIn('SUM(\'Fact\'[amount])', dax)
        self.assertIn('SUM(\'Fact\'[cost])', dax)
        self.assertIn('SELECTEDVALUE', dax)
        self.assertTrue(dax.endswith('BLANK())'))

    def test_average_is_aggregated_after_parameter_selection(self):
        dax = _translate_parameter_case_aggregate(self.child, 'avg')
        self.assertIn('AVERAGE(\'Fact\'[amount])', dax)
        self.assertNotIn('SUM(', dax)

    def test_unsupported_aggregate_is_not_guessed(self):
        self.assertIsNone(_translate_parameter_case_aggregate(self.child, 'countd'))

    def test_incomplete_parameter_enumeration_is_rejected(self):
        child = copy.deepcopy(self.child)
        child['referenced_parameters'][0]['allowed_values'] = ['Revenue', 'Costs', 'Units']
        self.assertIsNone(_translate_parameter_case_aggregate(child, 'sum'))

    def test_cross_source_reference_is_rejected(self):
        child = copy.deepcopy(self.child)
        child['referenced_fields'][0]['source_id'] = 'source-two'
        self.assertIsNone(_translate_parameter_case_aggregate(child, 'sum'))

    def test_non_numeric_and_cross_table_aggregations_are_rejected(self):
        child = copy.deepcopy(self.child)
        child['referenced_fields'][0]['source_datatype'] = 'string'
        self.assertIsNone(_translate_parameter_case_aggregate(child, 'sum'))
        child = copy.deepcopy(self.child)
        child['referenced_fields'][0]['target_table'] = 'Other'
        self.assertIsNone(_translate_parameter_case_aggregate(child, 'sum'))


if __name__ == '__main__':
    unittest.main()
