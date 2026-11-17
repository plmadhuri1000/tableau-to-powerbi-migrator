"""Native PBIR review previews must never be counted as migrated worksheets."""
import unittest
from src.powerbi_artifact_generator import safe_review_preview, collect_date_part_requests


class ReviewVisualPreviewTests(unittest.TestCase):
    def setUp(self):
        self.semantic = {
            'tables': ['Orders'], 'calc_map': {}, 'aggregate_calc_map': {},
            'date_part_map': {}, 'parameters': {},
        }
        self.visual = {
            'status': 'REVIEW_REQUIRED', 'target_visual_type': 'LINE_CHART',
            'target_context': {'fields': [
                {'source_field_id': '[Order Date]', 'target_table': 'Orders',
                 'target_column': 'Order Date', 'source_datatype': 'date',
                 'source_role': 'dimension', 'mapping_status': 'PLANNED'},
                {'source_field_id': '[Sales]', 'target_table': 'Orders',
                 'target_column': 'Sales', 'source_role': 'measure',
                 'mapping_status': 'PLANNED'},
            ]},
            'source_visual_evidence': {
                'columns': '[ds].[wk:Order Date:qk]',
                'rows': '[ds].[sum:Sales:qk]'
            },
        }

    def test_explicit_axis_and_value_allow_preview(self):
        self.assertTrue(safe_review_preview(self.visual, self.semantic))

    def test_no_measure_blocks_preview(self):
        self.visual['source_visual_evidence']['rows'] = None
        self.visual['target_context']['fields'].pop()
        self.assertFalse(safe_review_preview(self.visual, self.semantic))

    def test_explicit_suppression_is_respected(self):
        self.visual['artifact_generation_status'] = 'SUPPRESSED_WITH_DEVELOPER_REVIEW'
        self.assertFalse(safe_review_preview(self.visual, self.semantic))

    def test_weekly_grain_is_materialized(self):
        requests = collect_date_part_requests({'visuals': [self.visual]})
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0]['aggregation_token'], 'wk')
        self.assertEqual(requests[0]['helper_column'], 'Order Date__TableauWeek')


if __name__ == '__main__':
    unittest.main()
