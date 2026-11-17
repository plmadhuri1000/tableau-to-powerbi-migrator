"""An exactly bound aggregate filter must reach its intended KPI, not disappear."""
import copy
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from powerbi_artifact_generator import (
    recover_verified_scalar_filter_visuals, build_calculation_numeric_range_filter,
    visual_filter_config,
)

SID = '[Calculation_123]'

def fixture():
    binding = {'binding_kind':'CALCULATION', 'binding_status':'REVIEW_REQUIRED',
               'source_calculation_id':SID, 'source_field_id':SID,
               'artifact_dax_available':True, 'source_datatype':'real',
               'target_measure_name':'Metric'}
    filt = {'filter_class':'quantitative', 'included_values':'in-range',
            'minimum': 100.0, 'maximum': 200.0,
            'target_strategy':'POWER_BI_ADVANCED_FILTER',
            'migration_status':'REVIEW_REQUIRED',
            'review_reason':'FILTER_CALCULATION_REVIEW_REQUIRED', 'binding':binding}
    visual = {'status':'REVIEW_REQUIRED', 'target_visual_type':'MULTI_ROW_CARD',
              'review_reasons':['FILTER_CALCULATION_REVIEW_REQUIRED'],
              'source_visual_evidence':{'rows':None,'columns':None, 'mark_classes':['Automatic'],
                                        'filters':[filt]},
              'target_context':{'calculations':[{'source_calculation_id':SID,
                      'artifact_dax_available':True}]}}
    semantic = {'calc_map':{SID:{'object_type':'MEASURE','table':'Measures','name':'Metric',
                                   'translation_status':'GENERATED','validation_status':'PASS'}},
                'tables':['Measures']}
    return {'visuals':[visual]},semantic

class NumericKpiTests(unittest.TestCase):
    def test_verified_measure_filter_promotes_exact_kpi(self):
        plan,semantic=fixture()
        result=recover_verified_scalar_filter_visuals(plan,semantic)
        self.assertEqual(result['visuals'][0]['status'],'PLANNED')
        self.assertEqual(plan['visuals'][0]['status'],'REVIEW_REQUIRED')
        filt=result['visuals'][0]['source_visual_evidence']['filters'][0]
        encoded=build_calculation_numeric_range_filter(filt,semantic)
        self.assertEqual(encoded['type'],'Advanced')
        self.assertEqual(encoded['filter']['Where'][0]['Condition']['Between']['LowerBound']['Literal']['Value'],'100.0D')
        self.assertEqual(visual_filter_config(result['visuals'][0],semantic)['filters'][0]['type'],'Advanced')

    def test_no_promotion_without_physically_emitted_measure(self):
        plan,semantic=fixture()
        semantic['calc_map']={}
        self.assertEqual(recover_verified_scalar_filter_visuals(plan,semantic)['visuals'][0]['status'],'REVIEW_REQUIRED')

    def test_no_promotion_with_other_review_reasons(self):
        plan,semantic=fixture()
        plan['visuals'][0]['review_reasons'].append('TABLEAU_INDEX_PARTITION_ADDRESS_SORT_NOT_PROVEN')
        self.assertEqual(recover_verified_scalar_filter_visuals(plan,semantic)['visuals'][0]['status'],'REVIEW_REQUIRED')

    def test_no_promotion_when_filter_not_displayed(self):
        plan,semantic=fixture()
        plan['visuals'][0]['target_context']['calculations']=[]
        self.assertEqual(recover_verified_scalar_filter_visuals(plan,semantic)['visuals'][0]['status'],'REVIEW_REQUIRED')

    def test_rejects_inverted_or_unvalidated_filter(self):
        plan,semantic=fixture()
        filt=plan['visuals'][0]['source_visual_evidence']['filters'][0]
        filt['minimum']=300
        self.assertEqual(recover_verified_scalar_filter_visuals(plan,semantic)['visuals'][0]['status'],'REVIEW_REQUIRED')
        filt['minimum']=100
        filt['review_reason']='FILTER_CALCULATION_UNSUPPORTED'
        self.assertEqual(recover_verified_scalar_filter_visuals(plan,semantic)['visuals'][0]['status'],'REVIEW_REQUIRED')

    def test_no_promotion_of_layered_or_sorted_visual(self):
        plan,semantic=fixture()
        plan['visuals'][0]['source_visual_evidence']['mark_classes']=['Line','Circle']
        self.assertEqual(recover_verified_scalar_filter_visuals(plan,semantic)['visuals'][0]['status'],'REVIEW_REQUIRED')
        plan['visuals'][0]['source_visual_evidence']['mark_classes']=['Automatic']
        plan['visuals'][0]['source_visual_evidence']['computed_sorts']=[{'direction':'DESC'}]
        self.assertEqual(recover_verified_scalar_filter_visuals(plan,semantic)['visuals'][0]['status'],'REVIEW_REQUIRED')

if __name__=='__main__': unittest.main()
