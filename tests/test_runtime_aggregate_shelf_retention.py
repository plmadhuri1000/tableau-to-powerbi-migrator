import copy
import unittest
from src.runtime_safe_artifact_builder import sanitize_visual_plan


class RuntimeAggregateShelfRetentionTests(unittest.TestCase):
    def test_keeps_only_validated_exact_aggregate_shelf(self):
        calc_id = '[RowCalc]'
        dax = {'workbooks': [{'workbook_name': 'w', 'calculations': [
            {'source_calculation_id': '[AggregateCalc]', 'source_formula': '{COUNTD([RowCalc])}',
             'translation_status': 'GENERATED', 'dax_expression': 'CALCULATE(DISTINCTCOUNT(\'T\'[ID]))',
             'validation_status': 'PASS', 'target_name': 'Distinct IDs'}]}]}
        visual = {'workbooks': [{'workbook_name': 'w', 'visuals': [{
            'source_worksheet_name': 'v', 'target_visual_type': 'TABLE',
            'source_visual_evidence': {'rows': '[ds].[ctd:RowCalc:qk]'},
            'target_context': {'calculations': [{'source_calculation_id': calc_id, 'source_calculation_name': 'RowCalc',
                                               'translation_status': 'REVIEW_REQUIRED'}]}}]}]}
        report = sanitize_visual_plan(visual, dax)
        self.assertEqual(len(report['calculation_bindings_removed']), 0)
        self.assertTrue(visual['workbooks'][0]['visuals'][0]['target_context']['calculations'][0]['runtime_aggregate_shelf_covered'])

        for expression in ('[ds].[sum:RowCalc:qk]', '[ds].[none:RowCalc:qk]'):
            altered = copy.deepcopy(visual)
            altered['workbooks'][0]['visuals'][0]['source_visual_evidence']['rows'] = expression
            result = sanitize_visual_plan(altered, dax)
            self.assertEqual(len(result['calculation_bindings_removed']), 1)

    def test_rejects_unvalidated_aggregate(self):
        dax = {'workbooks': [{'workbook_name': 'w', 'calculations': [
            {'source_calculation_id': '[Agg]', 'source_formula': '{COUNTD([RowCalc])}',
             'translation_status': 'REVIEW_REQUIRED', 'dax_expression': '1', 'target_name': 'Bad'}]}]}
        visual = {'workbooks': [{'workbook_name': 'w', 'visuals': [{
            'source_worksheet_name': 'v', 'target_visual_type': 'TABLE',
            'source_visual_evidence': {'rows': '[ds].[ctd:RowCalc:qk]'},
            'target_context': {'calculations': [{'source_calculation_id': '[RowCalc]',
                                                'translation_status': 'REVIEW_REQUIRED'}]}}]}]}
        result = sanitize_visual_plan(visual, dax)
        self.assertEqual(len(result['calculation_bindings_removed']), 1)

if __name__ == '__main__':
    unittest.main()
