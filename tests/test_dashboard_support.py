"""Workbook-independent dashboard behavior and safety regression tests."""
import tempfile
import unittest
from pathlib import Path

import dashboard_support as support


class DashboardSupportTests(unittest.TestCase):
    def test_safe_extensions_and_names(self):
        self.assertEqual(support.safe_upload_name('Orders.TWBX'), 'Orders.TWBX')
        for name in ('../test.twbx', 'folder/test.twbx', r'folder\test.twbx',
                     'CON.twb', 'hello?.twbx', 'file.csv', '.twbx ', '..', ''):
            with self.subTest(name=name), self.assertRaises(ValueError):
                support.safe_upload_name(name)

    def test_dynamic_dashboard_breakdowns(self):
        rows = [{'worksheets_generated_count': 3, 'worksheets_total_count': 5},
                {'worksheets_generated_count': 1, 'worksheets_total_count': 2}]
        self.assertEqual(support.coverage_breakdown(rows),
                         {'generated': 4, 'withheld': 3, 'total': 7})
        self.assertEqual(support.coverage_breakdown([]),
                         {'generated': 0, 'withheld': 0, 'total': 0})
        self.assertEqual(support.action_breakdown([
            {'priority': 1}, {'priority': '2'}, {'priority': 2, 'status': 'resolved'},
            {'priority': 7}, {'priority': 'invalid'}]),
            {'Blocking': 1, 'Review': 1, 'Other': 2})
        self.assertEqual(support.dashboard_coverage([
            {'worksheets_created': 2, 'worksheets_total': 2},
            {'worksheets_created': 1, 'worksheets_total': 3},
            {'worksheets_created': 0, 'worksheets_total': 0}]),
            {'Complete': 1, 'Partial': 1, 'Not generated': 1})

    def test_no_role_specific_dashboard_copy(self):
        app = (Path(__file__).resolve().parents[1] / 'app' / 'results_app.py').read_text()
        self.assertNotIn('manager', app.lower())

    def test_staging_prevents_unintended_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / 'input'
            self.assertEqual(support.stage_upload(root, 'a.twb', b'one'), 'saved')
            self.assertEqual(support.stage_upload(root, 'a.twb', b'one'), 'unchanged')
            self.assertEqual(support.stage_upload(root, 'a.twb', b'two'), 'conflict')
            self.assertEqual((root / 'a.twb').read_bytes(), b'one')
            self.assertEqual(support.stage_upload(root, 'a.twb', b'two', replace=True), 'saved')
            self.assertEqual((root / 'a.twb').read_bytes(), b'two')

    def test_portfolio_counts_recorded_gates_and_visuals(self):
        rows = [
            {'deployment_status': 'READY', 'worksheets_generated_count': 4, 'worksheets_total_count': 4},
            {'deployment_status': 'BLOCKED', 'worksheets_generated_count': 1, 'worksheets_total_count': 3},
            {'deployment_status': 'REVIEW_PENDING', 'worksheets_generated_count': 2, 'worksheets_total_count': 3},
            {'deployment_status': 'UNKNOWN'},
        ]
        self.assertEqual(support.portfolio_health(rows), {
            'total': 4, 'ready': 1, 'review': 1, 'blocked': 1, 'unknown': 1,
            'worksheets_generated': 7, 'worksheets_total': 10,
        })


if __name__ == '__main__':
    unittest.main()

class VisualArtifactHealthTests(unittest.TestCase):
    def test_separates_native_preview_and_other_components(self):
        import json
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'powerbi_artifact').mkdir()
            (root / 'planning').mkdir()
            (root / 'powerbi_artifact' / 'artifact_manifest.json').write_text(json.dumps({
                'summary': {'planned_visuals': 10, 'worksheet_visuals_generated': 2,
                            'worksheet_visual_previews_generated': 1,
                            'worksheet_visuals_suppressed': 7, 'visuals_generated': 22}}))
            (root / 'planning' / 'visual_blocker_audit.json').write_text(json.dumps({
                'blocker_code_summary': [{'code': 'CALCULATION_NOT_MATERIALIZABLE',
                                          'affected_count': 7, 'affected_worksheets': ['A', 'B']}]}))
            result = support.visual_artifact_health(root)
            self.assertEqual((result['native'], result['previews'], result['suppressed'],
                              result['other_report_components']), (2, 1, 7, 19))
            self.assertEqual(result['blockers'][0]['affected_count'], 7)

    def test_missing_manifest_does_not_claim_success(self):
        with tempfile.TemporaryDirectory() as temp:
            result = support.visual_artifact_health(Path(temp))
            self.assertFalse(result['available'])
