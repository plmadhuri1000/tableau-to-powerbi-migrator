import unittest
from src.semantic_binding_contract import verified_measure_target
from src.guarded_lod_candidates import add_fixed_lod_review_suggestions
from src.powerbi_artifact_generator import semantic_measure_target

class Priority45Safety(unittest.TestCase):
    def setUp(self):
        self.good = {'object_type':'MEASURE','table':'Orders','name':'Customers CY','dax_expression':'DISTINCTCOUNT(Orders[Customer])','translation_status':'GENERATED','validation_status':'PASS'}
    def test_identity_prevents_name_fallback(self):
        self.assertIsNone(semantic_measure_target({'source_calculation_id':'[Other]', 'target_name':'Customers CY'}, {'calc_map':{'[CY]':self.good}}))
    def test_ambiguous_alias_does_not_bind(self):
        self.assertIsNone(semantic_measure_target({'target_name':'Customers CY'},{'calc_map':{'[A]':self.good, '[B]':{**self.good,'table':'Other'}}}))
    def test_verified_identity_binds(self):
        self.assertEqual(semantic_measure_target({'source_calculation_id':'[CY]'}, {'calc_map':{'[CY]':self.good}}), self.good)
    def test_failed_validation_does_not_bind(self):
        self.assertFalse(verified_measure_target({**self.good, 'validation_status':'FAIL'}))
        self.assertIsNone(semantic_measure_target({'source_calculation_id':'[CY]'}, {'calc_map':{'[CY]':{**self.good, 'validation_status':'FAIL'}}}))
    def test_fixed_remains_review_only(self):
        fields=[{'source_field_id':f'[{n}]','mapping_status':'PLANNED','target_table':'Orders','target_column':n,'target_reference':f"'Orders'[{n}]"} for n in ('Customer ID','Order ID')]
        d={'workbooks':[{'calculations':[{'source_calculation_id':'[L]', 'source_formula':'{ FIXED [Customer ID] : COUNTD([Order ID]) }','translation_status':'REVIEW_REQUIRED','referenced_fields':fields}]}]}
        self.assertEqual(len(add_fixed_lod_review_suggestions(d)),1)
        c=d['workbooks'][0]['calculations'][0]
        self.assertFalse(c['review_suggestion_context']['semantic_equivalence_proven'])
        self.assertTrue(c['review_suggestion_context']['requires_source_context_filter_classification'])
        self.assertNotIn('candidate_dax_expression',c)
if __name__=='__main__': unittest.main()

class AdditionalBindingGuards(unittest.TestCase):
    def test_unverified_statuses_never_bind(self):
        from src.semantic_binding_contract import verified_measure_target
        base = {'object_type':'MEASURE', 'table':'Sales', 'name':'M', 'translation_status':'GENERATED'}
        for status in ('FAIL','FAILED','INVALID','ERROR','REVIEW_REQUIRED','BLOCKED','PENDING','SKIPPED'):
            with self.subTest(status=status):
                self.assertFalse(verified_measure_target({**base, 'validation_status':status}))

    def test_verified_statuses_can_bind(self):
        from src.semantic_binding_contract import verified_measure_target
        base = {'object_type':'MEASURE', 'table':'Sales', 'name':'M', 'translation_status':'GENERATED'}
        for status in ('PASS','PASSED','VALID'):
            with self.subTest(status=status):
                self.assertTrue(verified_measure_target({**base, 'validation_status':status}))
