import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from report_coverage_audit import audit_report

class BindingAuditTests(unittest.TestCase):
    def test_unbound_chart_is_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'visual.json'
            path.write_text(json.dumps({'visual': {'visualType': 'lineChart'}}))
            result = audit_report(tmp)
            self.assertIn('DATA_VISUALS_WITHOUT_FIELD_BINDINGS', result['issues'])
            self.assertEqual(result['unbound_data_visual_count'], 1)

    def test_bound_chart_not_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'visual.json'
            path.write_text(json.dumps({'visual': {'visualType': 'lineChart', 'query': {'queryState': {'Y': {'projections': [{'field': 'measure'}]}}}}}))
            result = audit_report(tmp)
            self.assertNotIn('DATA_VISUALS_WITHOUT_FIELD_BINDINGS', result['issues'])
