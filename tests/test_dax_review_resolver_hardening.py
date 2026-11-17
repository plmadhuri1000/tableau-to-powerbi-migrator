"""Regression tests for DAX resolver semantic safety gates."""
import sys
import unittest
from pathlib import Path
# Place this file in the project's tests/ directory; import from sibling src/.
project_root = Path(__file__).resolve().parent.parent
if not (project_root / "src" / "dax_review_resolver.py").exists():
    project_root = Path.cwd()
if not (project_root / "src" / "dax_review_resolver.py").exists():
    raise RuntimeError("Run from the project root or place this test in tests/")
sys.path.insert(0, str(project_root / "src"))
import dax_review_resolver as resolver

class SafetyTests(unittest.TestCase):
    def test_rewrite_does_not_erase_validation_failures(self):
        doc = {'workbooks': [{'calculations': [{'source_calculation_id': 'x', 'candidate_dax_expression': "SUM(IF('Orders'[Year] = 2025, 'Orders'[Sales], BLANK()))", 'validation_status': 'FAIL', 'validation_issues': ['PRIOR_FAILURE']}]}]}
        changes = resolver.normalize_conditional_aggregate_candidates(doc)
        c = doc['workbooks'][0]['calculations'][0]
        self.assertEqual(len(changes),1)
        self.assertNotEqual(c['validation_status'], 'PASS')
        self.assertIn('PRIOR_FAILURE', c['validation_issues'])
        self.assertIn('REWRITTEN_DAX_REQUIRES_REVALIDATION', c['validation_issues'])
    def test_conditional_rewrite_blocks_unqualified_measure_reference(self):
        self.assertIsNone(resolver.rewrite_conditional_aggregate_candidate("SUM(IF([Gross Margin] > 0, 'Orders'[Sales], BLANK()))"))
    def test_window_suggestion_not_promoted_even_if_candidate_preexists(self):
        c = {'translation_status': 'REVIEW_REQUIRED', 'candidate_dax_expression':'[Measure]', 'validation_status':'PASS','validation_issues':[],'dependencies':[], 'source_formula':'WINDOW_AVG(SUM([Sales]))','semantic_review_reasons':[resolver.WINDOW_ADDRESSING_REVIEW_REASON,'TABLEAU_TABLE_CALCULATION_CONTEXT'], 'review_suggestion_context':{'semantic_equivalence_proven':False}}
        safe, blockers, _ = resolver.safe_validated_candidate(c, set())
        self.assertFalse(safe)
        self.assertIn('WINDOW_SUGGESTION_REQUIRES_SEMANTIC_PROOF', blockers)

if __name__ == '__main__': unittest.main()
