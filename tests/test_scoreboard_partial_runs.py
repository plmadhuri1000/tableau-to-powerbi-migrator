"""Regression: failed stages retain source-denominator worksheet counts."""
import json
import tempfile
import unittest
from pathlib import Path
from scoreboard import workbook_scores

class PartialRunCountsTests(unittest.TestCase):
    def test_failed_visual_agent_keeps_discovered_worksheets(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            (p/'metadata').mkdir()
            (p/'metadata'/'discovery.json').write_text(json.dumps({'workbooks':[{'worksheets':['A','B','C']}]}))
            r=workbook_scores(p)
            self.assertEqual(r['worksheets'], 3)
            self.assertEqual(r['visuals_generated_final'], 0)
            self.assertFalse(r['artifact_generated'])
            self.assertEqual(r['incomplete_reason'], 'VISUAL_PLAN_NOT_GENERATED')
    def test_no_hyper_preserves_source_inventory(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            (p/'metadata').mkdir()
            (p/'materialized_source').mkdir()
            (p/'metadata'/'discovery.json').write_text(json.dumps({'workbooks':[{'worksheets':['A','B']}]}))
            (p/'materialized_source'/'source_manifest.json').write_text(json.dumps({'generation_status':'REVIEW_REQUIRED','review_items':[{'code':'NO_PACKAGED_HYPER_SOURCE'}]}))
            r=workbook_scores(p)
            self.assertEqual(r['worksheets'], 2)
            self.assertEqual(r['incomplete_reason'], 'NO_PACKAGED_HYPER_SOURCE')

if __name__ == '__main__': unittest.main()
