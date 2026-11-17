"""Cross-worksheet addressing and WINDOW frame safety regressions."""
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from dax_review_resolver import add_contextual_table_calc_candidates


class ContextIntegrityTests(unittest.TestCase):
    def _run(self, formula, axes=('tmn',), field="'Orders'[Sales]"):
        calculation = {
            'source_calculation_id': '[Moving]',
            'source_calculation_name': 'Moving',
            'source_formula': formula,
            'translation_status': 'REVIEW_REQUIRED',
            'referenced_fields': [{'target_reference': field}],
        }
        visuals = []
        for index, grain in enumerate(axes):
            axis = ({'binding_kind': 'FIELD', 'binding_status': 'PLANNED',
                     'source_role': 'dimension', 'aggregation_token': grain,
                     'target_table': 'Orders', 'target_column': 'Order Date'}
                    if grain else {})
            visuals.append({
                'source_worksheet_name': f'Sheet{index}',
                'source_visual_evidence': {
                    'rows': '[ds].[usr:Moving:qk]',
                    'column_axis': axis, 'mark_encodings': [],
                },
                'target_context': {'calculations': [{'source_calculation_id': '[Moving]'}]},
            })
        dax = {'workbooks': [{'workbook_name': 'W', 'calculations': [calculation]}]}
        visual = {'workbooks': [{'workbook_name': 'W', 'visuals': visuals}]}
        return add_contextual_table_calc_candidates(dax, visual), calculation

    def test_trailing_window_candidate(self):
        result, calc = self._run('WINDOW_AVG(SUM([Sales]), -2, 0)')
        self.assertEqual(len(result), 1)
        self.assertIn('TOPN(3,', calc['candidate_dax_expression'])

    def test_positive_start_not_interpreted_as_trailing(self):
        result, calc = self._run('WINDOW_AVG(SUM([Sales]), 2, 0)')
        self.assertEqual(result, [])
        self.assertNotIn('candidate_dax_expression', calc)

    def test_zero_frame_current_mark_candidate(self):
        result, calc = self._run('WINDOW_AVG(SUM([Sales]), 0, 0)')
        self.assertEqual(len(result), 1)
        self.assertIn('TOPN(1,', calc['candidate_dax_expression'])

    def test_unknown_second_sheet_cannot_be_ignored(self):
        result, calc = self._run('WINDOW_AVG(SUM([Sales]), -2, 0)', ('tmn', None))
        self.assertEqual(result, [])
        self.assertNotIn('candidate_dax_expression', calc)

    def test_unknown_second_sheet_blocks_lookup(self):
        result, calc = self._run('(SUM([Sales]) - LOOKUP(SUM([Sales]), -1)) / LOOKUP(SUM([Sales]), -1)', ('yr', None))
        self.assertEqual(result, [])
        self.assertNotIn('candidate_dax_expression', calc)

    def test_unknown_second_sheet_blocks_running_total(self):
        result, calc = self._run('RUNNING_SUM(SUM([Sales]))', ('tmn', None))
        self.assertEqual(result, [])
        self.assertNotIn('candidate_dax_expression', calc)

if __name__ == '__main__':
    unittest.main()
