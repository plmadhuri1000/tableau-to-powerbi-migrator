import unittest
from src.best_effort_artifact_builder import candidate_is_usable

class TestCandidateFidelity(unittest.TestCase):
    def test_rejects_bad_validation_status(self):
        self.assertFalse(candidate_is_usable({'candidate_dax_expression':'SUM(\'T\'[X])','validation_status':'FAIL'}))
    def test_rejects_tableau_function(self):
        self.assertFalse(candidate_is_usable({'candidate_dax_expression':'WINDOW_SUM([Sales])'}))
    def test_preserves_string_literal(self):
        self.assertTrue(candidate_is_usable({'candidate_dax_expression':'IF([Measure] = "WINDOW_SUM(foo)", 1, 0)', 'validation_status':'PASS'}))
    def test_rejects_blank_and_nonstring(self):
        self.assertFalse(candidate_is_usable({'candidate_dax_expression':'   '}))
        self.assertFalse(candidate_is_usable({'candidate_dax_expression':{'x':1}}))
    def test_rejects_unsupported_lod(self):
        self.assertFalse(candidate_is_usable({'candidate_dax_expression':'{ FIXED [Category] : SUM([Sales]) }'}))
if __name__ == '__main__': unittest.main()
