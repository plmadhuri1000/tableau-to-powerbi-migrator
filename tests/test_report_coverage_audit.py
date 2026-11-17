import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from report_coverage_audit import audit_report

class CoverageAuditTests(unittest.TestCase):
    def test_decorations_are_not_business_charts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for index, kind in enumerate(('textbox', 'image', 'slicer', 'lineChart')):
                directory = root / str(index)
                directory.mkdir()
                (directory / 'visual.json').write_text(json.dumps({'visual': {'visualType': kind}}))
            result = audit_report(root, expected_worksheets=12)
            self.assertEqual(result['data_visual_objects'], 1)
            self.assertEqual(result['non_data_visual_objects'], 3)
            self.assertIn('DATA_VISUAL_COUNT_BELOW_SOURCE_WORKSHEETS', result['issues'])

    def test_invalid_visuals_do_not_crash_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'visual.json').write_text('{bad json')
            result = audit_report(tmp)
            self.assertEqual(result['unreadable_visual_objects'], 1)
            self.assertIn('UNREADABLE_VISUAL_DEFINITIONS', result['issues'])

    def test_empty_report_is_not_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = audit_report(tmp)
            self.assertIn('NO_VISUAL_OBJECTS', result['issues'])

if __name__ == '__main__':
    unittest.main()
