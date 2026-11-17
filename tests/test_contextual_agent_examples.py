import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from agent_examples import select_batch_examples

class ContextualExamplesTests(unittest.TestCase):
    def test_lod_and_window_selected_without_unrelated_examples(self):
        result = select_batch_examples('dax', [
            {'source_formula': '{FIXED [Area]:SUM([Price])}'},
            {'source_formula': 'WINDOW_MAX(SUM([Price]))'},
        ])
        self.assertIn('grouping, filter order', result)
        self.assertIn('partition, addressing', result)
        self.assertNotIn('COUNTD([Identifier])', result)

    def test_parameter_and_division_selected(self):
        result = select_batch_examples('dax', [{'source_formula': 'SUM(IF [Parameters].[Year] = YEAR([Date]) THEN [Price] END) / [Count]'}])
        self.assertIn('typed parameter', result)
        self.assertIn('DIVIDE(', result)

    def test_visual_line_example_and_limit(self):
        result = select_batch_examples('visual', [{'source_visual_evidence': {'mark_type':'line', 'shelves':['Date','Sales']}}], limit=1)
        self.assertIn('LINE_CHART', result)
        self.assertNotIn('CLUSTERED_BAR_CHART', result)

    def test_off_switch(self):
        with patch.dict(os.environ, {'TABLEAU_AGENT_EXAMPLES': '0'}):
            self.assertEqual('', select_batch_examples('dax', [{'source_formula':'WINDOW_MAX(SUM([Sales]))'}]))
            self.assertEqual('', select_batch_examples('visual', [{'source_visual_evidence': {'marks':'bar'}}]))

if __name__ == '__main__': unittest.main()
