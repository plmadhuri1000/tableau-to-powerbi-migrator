import unittest
from src.dax_review_resolver import safe_validated_candidate

class InlineDependencySafety(unittest.TestCase):
    def base(self):
        return {
            'translation_status':'REVIEW_REQUIRED',
            'candidate_dax_expression':'CALCULATE(DISTINCTCOUNTNOBLANK(\'Orders\'[Customer ID]))',
            'validation_status':'PASS', 'validation_issues':[],
            'source_formula':'COUNTD([A])',
            'dependencies':[{'source_calculation_id':'[A]'}],
            'contextual_candidate':{
                'method':'TABLEAU_PERIOD_COMPARISON_DAX',
                'semantic_equivalence_proven':True,
                'source_aggregation_inlined':True,
                'inlined_dependency_ids':['[A]'],
            },
        }
    def test_exact_inlined_child_exempt(self):
        safe, blockers, _ = safe_validated_candidate(self.base(),set())
        self.assertTrue(safe,blockers)
    def test_unrelated_blocker_not_exempt(self):
        c=self.base();c['dependencies'].append({'source_calculation_id':'[OtherLOD]'})
        safe,blockers,_=safe_validated_candidate(c,set())
        self.assertFalse(safe)
        self.assertTrue(any('[OtherLOD]' in b for b in blockers))
    def test_legacy_bool_not_enough(self):
        c=self.base();del c['contextual_candidate']['inlined_dependency_ids']
        safe,blockers,_=safe_validated_candidate(c,set())
        self.assertFalse(safe)
    def test_generated_dependency_satisfies_unexempt(self):
        c=self.base();c['dependencies'].append({'source_calculation_id':'[OtherLOD]'})
        safe,blockers,_=safe_validated_candidate(c,{'[OtherLOD]'})
        self.assertTrue(safe,blockers)
if __name__=='__main__':unittest.main()
