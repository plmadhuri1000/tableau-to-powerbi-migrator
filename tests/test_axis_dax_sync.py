import unittest
from src.dax_review_resolver import sync_visual_plan


class AxisDaxSyncTests(unittest.TestCase):
    def test_refreshes_exact_source_id_on_compound_and_simple_axes(self):
        source = '[Calculation_123]'
        axis = {'binding_kind':'CALCULATION','source_field_id':source,'binding_status':'REVIEW_REQUIRED'}
        other = {'binding_kind':'CALCULATION','source_field_id':'[different]','binding_status':'REVIEW_REQUIRED'}
        visual = {'workbooks':[{'workbook_name':'W','visuals':[{'source_visual_evidence':{'row_axis':axis,'row_axis_components':[axis,other]},'target_context':{}}]}]}
        dax = {'workbooks':[{'workbook_name':'W','calculations':[{'source_calculation_id':source,'translation_status':'GENERATED','artifact_dax_available':True,'artifact_semantic_review_required':False}]}]}
        self.assertGreater(sync_visual_plan(visual,dax),0)
        self.assertEqual(axis['binding_status'],'PLANNED')
        self.assertEqual(other['binding_status'],'REVIEW_REQUIRED')
    def test_review_only_candidate_is_never_promoted_to_planned_axis(self):
        source = '[Calculation_123]'
        axis = {'binding_kind':'CALCULATION','source_field_id':source,'binding_status':'REVIEW_REQUIRED'}
        visual = {'workbooks':[{'workbook_name':'W','visuals':[{'source_visual_evidence':{'column_axis':axis},'target_context':{}}]}]}
        dax = {'workbooks':[{'workbook_name':'W','calculations':[{'source_calculation_id':source,'translation_status':'REVIEW_REQUIRED','artifact_dax_available':True,'artifact_semantic_review_required':True}]}]}
        sync_visual_plan(visual,dax)
        self.assertEqual(axis['binding_status'],'REVIEW_REQUIRED')
        self.assertTrue(axis['artifact_semantic_review_required'])

if __name__ == '__main__':
    unittest.main()
