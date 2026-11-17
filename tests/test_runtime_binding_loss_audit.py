"""Ensure runtime sanitization does not hide lost Tableau calculation semantics."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from runtime_safe_artifact_builder import sanitize_visual_plan

class RuntimeBindingLossTests(unittest.TestCase):
    def test_unavailable_calculation_is_recorded_on_visual(self):
        visual = {
            'source_worksheet_name': 'Revenue by Category',
            'target_visual_type': 'CLUSTERED_BAR_CHART',
            'target_context': {'fields': [], 'calculations': [
                {'source_calculation_id': 'c1', 'source_calculation_name': 'Revenue',
                 'target_name': 'Revenue'}]},
        }
        vp = {'workbooks': [{'workbook_name':'Example', 'visuals':[visual]}]}
        dp = {'workbooks':[{'workbook_name':'Example', 'calculations':[]}]}
        result = sanitize_visual_plan(vp, dp)
        self.assertTrue(visual['runtime_binding_review_required'])
        self.assertEqual(visual['runtime_removed_calculations'], ['Revenue'])
        self.assertEqual(result['visuals_losing_calculation_bindings'][0]['removed'], 1)
        self.assertEqual(visual['target_context']['calculations'], [])

if __name__ == '__main__':
    unittest.main()
