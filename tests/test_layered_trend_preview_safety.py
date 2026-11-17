"""Layered line/circle previews must retain exact source-selected measures."""
import unittest
from src.powerbi_artifact_generator import explicit_layered_trend_preview_state


class LayeredTrendSafetyTests(unittest.TestCase):
    def example(self):
        def member(calculation):
            return {'raw_expression': f'[ds].[sum:{calculation}:qk]',
                    'source_field_id': f'[{calculation}]',
                    'binding_kind': 'CALCULATION', 'aggregation_token': 'sum'}
        visual = {'source_visual_evidence': {
            'rows': '([ds].[Multiple Values] + [ds].[usr:Other:qk])',
            'mark_classes': ['Automatic', 'Line', 'Circle'],
            'column_axis': {'binding_kind': 'FIELD', 'source_field_id': '[Date]',
                            'target_table': 'Fact', 'target_column': 'Date',
                            'source_datatype': 'date', 'aggregation_token': 'mn'},
            'filters': [{'filter_class': 'categorical', 'binding': {'special_field': 'Measure Names'},
                         'member_bindings': [member('A'), member('B')]}]}}
        semantic = {'tables': {'Fact'}, 'calc_map': {}, 'parameters': {},
                    'date_part_map': {('Fact', 'Date', 'mn'): {'table': 'Fact', 'column': 'Month'}},
                    'aggregate_calc_map': {('[A]', 'sum'): {'table': 'Measures', 'name': 'A Sum'},
                                           ('[B]', 'sum'): {'table': 'Measures', 'name': 'B Sum'}}}
        return visual, semantic

    def test_complete_aggregate_selection_is_previewable(self):
        visual, semantic = self.example()
        state = explicit_layered_trend_preview_state(visual, semantic)
        self.assertIsNotNone(state)
        self.assertEqual(len(state['Y']['projections']), 2)
        self.assertEqual(state['Category']['projections'][0]['queryRef'], 'Fact.Month')

    def test_missing_aggregate_blocks_incomplete_series(self):
        visual, semantic = self.example()
        del semantic['aggregate_calc_map'][('[B]', 'sum')]
        self.assertIsNone(explicit_layered_trend_preview_state(visual, semantic))

    def test_active_filter_blocks_preview(self):
        visual, semantic = self.example()
        visual['source_visual_evidence']['filters'].append({
            'filter_class': 'categorical', 'members': ['east'], 'binding': {'binding_kind': 'FIELD'}})
        self.assertIsNone(explicit_layered_trend_preview_state(visual, semantic))

    def test_unsupported_marks_block_preview(self):
        visual, semantic = self.example()
        visual['source_visual_evidence']['mark_classes'].append('Bar')
        self.assertIsNone(explicit_layered_trend_preview_state(visual, semantic))

if __name__ == '__main__': unittest.main()
