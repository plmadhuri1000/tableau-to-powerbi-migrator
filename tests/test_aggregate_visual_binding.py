"""Prevent loss of Tableau aggregate shelf references during PBIR generation."""
import unittest
from src.powerbi_artifact_generator import projection


class AggregateVisualBindingTests(unittest.TestCase):
    def test_ctd_uses_explicit_aggregate_measure(self):
        semantic = {
            'calc_map': {},
            'aggregate_calc_map': {
                ('[RowCustomers]', 'countd'): {'table': 'MigrationMeasures', 'name': 'Customers CY', 'object_type': 'MEASURE'}
            },
        }
        result = projection({'_kind': 'calculation', 'source_calculation_id': '[RowCustomers]'}, 'ctd', semantic)
        self.assertEqual(result['nativeQueryRef'], 'Customers CY')
        self.assertEqual(result['field']['Measure']['Property'], 'Customers CY')

    def test_no_aggregate_match_is_not_invented(self):
        semantic = {'calc_map': {}, 'aggregate_calc_map': {('[RowCustomers]', 'countd'): {'table': 'M', 'name': 'CY'}}}
        self.assertIsNone(projection({'_kind': 'calculation', 'source_calculation_id': '[RowCustomers]'}, 'sum', semantic))

    def test_ambiguous_aggregate_is_not_bound(self):
        semantic = {'calc_map': {}, 'aggregate_calc_map': {('[RowCustomers]', 'countd'): {}}}
        self.assertIsNone(projection({'_kind': 'calculation', 'source_calculation_id': '[RowCustomers]'}, 'ctd', semantic))


if __name__ == '__main__':
    unittest.main()
