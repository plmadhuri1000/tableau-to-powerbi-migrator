import json
import tempfile
import unittest
from pathlib import Path
from report_coverage_audit import audit_report

class BoundCoverageTests(unittest.TestCase):
    def test_unbound_chart_does_not_satisfy_worksheet_coverage(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/'visual.json'
            p.write_text(json.dumps({'visual': {'visualType': 'lineChart', 'query': {'queryState': {}}}}))
            result = audit_report(d, expected_worksheets=1)
            self.assertEqual(result['bound_data_visual_objects'], 0)
            self.assertIn('BOUND_DATA_VISUAL_COUNT_BELOW_SOURCE_WORKSHEETS', result['issues'])
    def test_bound_chart_satisfies_single_worksheet_coverage(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/'visual.json'
            p.write_text(json.dumps({'visual': {'visualType': 'lineChart', 'query': {'queryState': {'Y': {'projections': [1]}}}}}))
            result = audit_report(d, expected_worksheets=1)
            self.assertEqual(result['bound_data_visual_objects'], 1)
            self.assertNotIn('BOUND_DATA_VISUAL_COUNT_BELOW_SOURCE_WORKSHEETS', result['issues'])
