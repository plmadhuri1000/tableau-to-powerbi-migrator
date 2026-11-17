"""Regression coverage for unsafe-DAX suppression across workbook boundaries."""
import unittest
from src.runtime_safe_artifact_builder import sanitize_dax_plan


class UnsafeWorkbookScopeTests(unittest.TestCase):
    def test_unsafe_measure_retains_owning_workbook(self):
        plan = {'workbooks': [
            {'workbook_name': 'A', 'calculations': [
                {'target_name': 'Metric', 'translation_status': 'GENERATED',
                 'planned_target_object_type': 'MEASURE',
                 'dax_expression': "SELECTEDVALUE('Orders'[Amount])"}
            ]},
            {'workbook_name': 'B', 'calculations': [
                {'target_name': 'Metric', 'translation_status': 'GENERATED',
                 'planned_target_object_type': 'MEASURE',
                 'dax_expression': "SUM('Orders'[Amount])"}
            ]},
        ]}
        audit = sanitize_dax_plan(plan)
        dropped = audit.get('unsafe_single_value_measures', [])
        self.assertEqual(len(dropped), 1)
        self.assertEqual(dropped[0]['workbook_name'], 'A')
        self.assertEqual(dropped[0]['target_name'], 'Metric')
        self.assertIsNone(plan['workbooks'][0]['calculations'][0]['dax_expression'])
        self.assertEqual(plan['workbooks'][1]['calculations'][0]['dax_expression'], "SUM('Orders'[Amount])")


if __name__ == '__main__':
    unittest.main()
