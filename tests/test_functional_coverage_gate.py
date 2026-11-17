"""Regression: source worksheet suppression must not silently pass."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from src.artifact_validator import validate_plan_coverage

class FunctionalCoverageGateTests(unittest.TestCase):
    def test_all_suppressed_is_error(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/'planning').mkdir()
            (root/'powerbi_artifact').mkdir()
            import json
            (root/'planning'/'visual_plan.json').write_text(json.dumps({'workbooks':[{'visuals':[{'name':'a'},{'name':'b'}]}]}))
            (root/'powerbi_artifact'/'artifact_manifest.json').write_text(json.dumps({'summary':{'worksheet_visuals_generated':0,'worksheet_visuals_suppressed':2}}))
            issues=[]
            validate_plan_coverage(root, {'visuals':[], 'pages':[]}, {'tables':{}}, issues)
            self.assertTrue(any(x['code']=='SOURCE_WORKSHEETS_SUPPRESSED' and x['severity']=='ERROR' for x in issues))

    def test_partial_suppression_is_review_not_error(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / 'planning').mkdir()
            (root / 'powerbi_artifact').mkdir()
            (root / 'planning' / 'visual_plan.json').write_text(json.dumps({
                'workbooks': [{'visuals': [{'name': str(i)} for i in range(12)]}]
            }))
            (root / 'powerbi_artifact' / 'artifact_manifest.json').write_text(json.dumps({
                'summary': {'worksheet_visuals_generated': 2, 'worksheet_visuals_suppressed': 10}
            }))
            issues = []
            validate_plan_coverage(root, {'visuals': [], 'pages': []}, {'tables': {}}, issues)
            self.assertTrue(any(x['code'] == 'SOURCE_WORKSHEETS_SUPPRESSED' and x['severity'] == 'WARNING' and not x['deployment_blocker'] for x in issues))

if __name__=='__main__': unittest.main()
