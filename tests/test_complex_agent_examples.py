import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from agent_examples import select_batch_examples

class ComplexExamplesTests(unittest.TestCase):
    def test_nested_lod_and_filter_safety(self):
        result = select_batch_examples('dax', [{'source_formula': 'AVG({ FIXED [Customer ID]: SUM([Sales]) })'}])
        self.assertIn('intermediate customer-grain', result)
        self.assertIn('filter order', result)
    def test_window_frame(self):
        result = select_batch_examples('dax', [{'source_formula': 'WINDOW_MAX(SUM([Sales])) / WINDOW_SUM(SUM([Sales]))'}])
        self.assertIn('addressing', result)
        self.assertIn('REVIEW_REQUIRED', result)
    def test_parameter_period(self):
        result = select_batch_examples('dax', [{'source_formula': 'IF [Parameters].[Year] = YEAR([Order Date]) THEN [Sales] END'}])
        self.assertIn('COMPLEX PARAMETER', result)
    def test_dual_axis(self):
        result = select_batch_examples('visual', [{'source_visual_evidence': {'mark_types': ['bar', 'line'], 'axis': 'dual'}}])
        self.assertIn('LINE_AND_CLUSTERED_COLUMN_CHART', result)
    def test_measure_names(self):
        result = select_batch_examples('visual', [{'source_visual_evidence': {'filters': ['Measure Names']}}])
        self.assertIn('COMPLEX MEASURE NAMES', result)
    def test_switch(self):
        with patch.dict(os.environ, {'TABLEAU_AGENT_EXAMPLES': '0'}):
            self.assertEqual(select_batch_examples('dax', [{'source_formula': 'WINDOW_MAX(SUM([Sales]))'}]), '')

if __name__ == '__main__': unittest.main()
