import unittest
from period_comparison import translate_direct_period_ratio, add_period_comparison_candidates


class DirectPeriodRatioTests(unittest.TestCase):
    def setUp(self):
        self.calc = {
            'source_formula': 'SUM(IF YEAR([Order Date]) = [Parameters].[Year] - 1 THEN [Sales] END) / COUNTD(IF YEAR([Order Date]) = [Parameters].[Year] - 1 THEN [Customer ID] END)',
            'referenced_fields': [
                {'target_column': c, 'target_table': 'Orders', 'target_reference': f"'Orders'[{c}]"}
                for c in ('Order Date', 'Sales', 'Customer ID')
            ],
            'referenced_parameters': [{'source_parameter_id': '[Year]', 'target_binding_status': 'PLANNED', 'target_strategy': 'POWER_BI_NUMERIC_PARAMETER', 'target_reference': "'Parameter_Year'[Value]"}],
            'translation_status': 'REVIEW_REQUIRED',
        }

    def test_matching_direct_period_ratio(self):
        dax = translate_direct_period_ratio(self.calc)
        self.assertIn('DIVIDE(', dax)
        self.assertIn("SUM('Orders'[Sales])", dax)
        self.assertIn("DISTINCTCOUNTNOBLANK('Orders'[Customer ID])", dax)
        self.assertEqual(dax.count(' - 1'), 2)

    def test_mismatched_year_predicate_blocked(self):
        self.calc['source_formula'] = self.calc['source_formula'].replace(' - 1 THEN [Customer ID]', ' THEN [Customer ID]')
        self.assertIsNone(translate_direct_period_ratio(self.calc))

    def test_ambiguous_column_blocked(self):
        self.calc['referenced_fields'].append(dict(self.calc['referenced_fields'][1]))
        self.assertIsNone(translate_direct_period_ratio(self.calc))

    def test_cross_table_blocked(self):
        self.calc['referenced_fields'][2]['target_table'] = 'Customers'
        self.assertIsNone(translate_direct_period_ratio(self.calc))

    def test_unplanned_parameter_blocked(self):
        self.calc['referenced_parameters'][0]['target_binding_status'] = 'REVIEW_REQUIRED'
        self.assertIsNone(translate_direct_period_ratio(self.calc))

    def test_candidate_integrates_without_promoting(self):
        wb = {'workbooks': [{'calculations': [self.calc]}]}
        added = add_period_comparison_candidates(wb)
        self.assertEqual(len(added), 1)
        self.assertEqual(self.calc['translation_status'], 'REVIEW_REQUIRED')
        self.assertTrue(self.calc['contextual_candidate']['source_aggregation_inlined'])

if __name__ == '__main__':
    unittest.main()
