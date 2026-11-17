import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from period_comparison import translate_measure_percent_difference

class TestMeasurePercentDifference(unittest.TestCase):
    def setUp(self):
        self.source = {
            '[a]': {'target_reference':'[Current]', 'dax_expression':'SUM(\'T\'[x])', 'translation_status':'GENERATED','planned_target_object_type':'MEASURE'},
            '[b]': {'target_reference':'[Previous]', 'dax_expression':'SUM(\'T\'[y])', 'translation_status':'GENERATED','planned_target_object_type':'MEASURE'},
        }
        self.calc = {'source_formula':'(SUM([a]) - SUM([b])) / SUM([b])', 'dependencies':[{'source_calculation_id':'[a]'}, {'source_calculation_id':'[b]'}]}
    def test_exact(self):
        self.assertEqual(translate_measure_percent_difference(self.calc,self.source),'DIVIDE(([Current] - [Previous]), [Previous])')
    def test_denominator_mismatch(self):
        self.calc['source_formula']='(SUM([a]) - SUM([b])) / SUM([a])'
        self.assertIsNone(translate_measure_percent_difference(self.calc,self.source))
    def test_upstream_not_generated(self):
        self.source['[b]']['translation_status']='REVIEW_REQUIRED'
        self.assertIsNone(translate_measure_percent_difference(self.calc,self.source))
    def test_unproven_dependency(self):
        self.calc['dependencies']=[]
        self.assertIsNone(translate_measure_percent_difference(self.calc,self.source))
