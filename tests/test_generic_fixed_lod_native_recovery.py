"""End-to-end-safe deterministic FIXED COUNTD / numeric bin translations."""
import copy
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))
from tableau_fixed_lod_recovery import recover_fixed_countd_bins, bind_recovered_fixed_lod
from tableau_countd_binding import make_countd_measures
from powerbi_artifact_generator import projection, is_measure

DS='ds-one'


def metadata(formula='{ FIXED [Customer]: COUNTD([Order]) }', numeric_bin=True):
    fields=[{'id':'[Calculation_1]','name':'Orders per customer','calculation':{'attributes':{'class':'tableau','formula':formula}}}]
    if numeric_bin:
        fields.append({'id':'[Orders bin]','name':'Orders bin','calculation':{'attributes':{
            'class':'bin','formula':'[Calculation_1]','size':'1','peg':'0','decimals':'0'}}})
    return {'workbooks':[{'data_sources':[{'id':DS,'fields':fields}]}]}


def mappings(value_table='Orders'):
    return [{'source_data_source_id':DS,'source_field_id':'[Customer]',
             'target_table':'Orders','target_field_name':'Customer','status':'PLANNED'},
            {'source_data_source_id':DS,'source_field_id':'[Order]',
             'target_table':value_table,'target_field_name':'Order','status':'PLANNED'}]


class FixedCountdRecoveryTests(unittest.TestCase):
    def test_exact_fixed_lod_and_bin(self):
        result=recover_fixed_countd_bins(metadata(),mappings(),{'Orders'},set())
        self.assertEqual(len(result),2)
        self.assertIn("ALLEXCEPT('Orders', 'Orders'[Customer])", result[0]['dax_expression'])
        self.assertIn("DISTINCTCOUNTNOBLANK('Orders'[Order])",result[0]['dax_expression'])
        self.assertEqual(result[1]['dax_expression'],"FLOOR('Orders'[Orders per customer], 1)")

    def test_cross_table_fixed_not_invented(self):
        self.assertEqual(recover_fixed_countd_bins(metadata(),mappings('Customers'),{'Orders','Customers'},set()),[])

    def test_conditional_source_formula_stays_review(self):
        expression='{ FIXED [Customer]: COUNTD(IF [Selected Year] THEN [Order] END) }'
        self.assertEqual(recover_fixed_countd_bins(metadata(expression),mappings(),{'Orders'},set()),[])

    def test_nonphysical_fixed_group_stays_review(self):
        bad=mappings()[:1]
        self.assertEqual(recover_fixed_countd_bins(metadata(),bad,{'Orders'},set()),[])

    def test_nonzero_bin_peg_not_synthesized(self):
        doc=metadata();doc['workbooks'][0]['data_sources'][0]['fields'][1]['calculation']['attributes']['peg']='2'
        self.assertEqual(len(recover_fixed_countd_bins(doc,mappings(),{'Orders'},set())),1)

    def test_bad_bin_size_not_synthesized(self):
        doc=metadata();doc['workbooks'][0]['data_sources'][0]['fields'][1]['calculation']['attributes']['size']='0'
        self.assertEqual(len(recover_fixed_countd_bins(doc,mappings(),{'Orders'},set())),1)

    def test_unrestricted_only_promotable(self):
        recovered=recover_fixed_countd_bins(metadata(),mappings(),{'Orders'},set())
        axis={'source_id':DS,'source_field_id':'[Orders bin]','binding_kind':'CALCULATION','binding_status':'REVIEW_REQUIRED'}
        visual={'status':'REVIEW_REQUIRED','review_reasons':['AXIS_CALCULATION_REVIEW_REQUIRED','FILTER_CALCULATION_REVIEW_REQUIRED'],
                'target_visual_type':'CLUSTERED_COLUMN_CHART', 'target_context':{'fields':[],'calculations':[]},
                'source_visual_evidence':{'row_axis_components':[{'source_id':DS,'source_field_id':'[Customer]','binding_kind':'FIELD','binding_status':'PLANNED'}],
                                          'column_axis_components':[copy.deepcopy(axis)],'column_axis':copy.deepcopy(axis),
                                          'mark_classes':['Automatic'], 'mark_encodings':[{'channel':'TEXT'}],
                                          'filters':[{'filter_class':'categorical','group_functions':['level-members'], 'members':[],
                                                      'binding':copy.deepcopy(axis)}]}}
        result=bind_recovered_fixed_lod({'visuals':[visual]},recovered)['visuals'][0]
        self.assertEqual(result['status'],'PLANNED')
        self.assertEqual(result['source_visual_evidence']['column_axis']['target_column'],'Orders bin')
        strict=copy.deepcopy(visual)
        strict['source_visual_evidence']['filters'][0]['members']=['only A']
        self.assertEqual(bind_recovered_fixed_lod({'visuals':[strict]},recovered)['visuals'][0]['status'],'REVIEW_REQUIRED')

    def test_source_collision_does_not_use_wrong_lod(self):
        doc=metadata()
        source=copy.deepcopy(doc['workbooks'][0]['data_sources'][0])
        source['id']='ds-two'
        doc['workbooks'][0]['data_sources'].append(source)
        maps=mappings()+[{**x,'source_data_source_id':'ds-two'} for x in mappings()]
        self.assertEqual(recover_fixed_countd_bins(doc,maps,{'Orders'},set()),[])


class PhysicalCountdTests(unittest.TestCase):
    def test_distinct_count_is_measure_despite_source_dimension_role(self):
        self.assertTrue(is_measure({'_kind':'field','source_role':'dimension'}, 'ctd'))
        self.assertFalse(is_measure({'_kind':'field','source_role':'dimension'}, 'none'))

    def test_explicit_ctd_creates_noblank_measure(self):
        visual={'visuals':[{'source_visual_evidence':{'rows':'[ds-one].[ctd:Customer:qk]'}}]}
        plan=[{'source_data_source_id':DS,'source_field_id':'[Customer]','target_table':'Orders',
               'target_field_name':'Customer','status':'PLANNED'}]
        result,mapping=make_countd_measures(visual,plan,{'Orders'},set())
        self.assertEqual(len(result),1)
        self.assertEqual(result[0]['dax_expression'],"DISTINCTCOUNTNOBLANK('Orders'[Customer])")
        p=projection({'_kind':'field','mapping_status':'PLANNED','target_table':'Orders','target_column':'Customer'},'ctd',
                     {'tables':{'Orders'},'physical_countd_map':mapping})
        self.assertIn('Measure',p['field'])

    def test_implicit_ctd_without_helper_is_not_allowed(self):
        self.assertIsNone(projection({'_kind':'field','mapping_status':'PLANNED',
                                      'target_table':'Orders','target_column':'Customer'},'ctd',
                                     {'tables':{'Orders'},'physical_countd_map':{}}))


if __name__=='__main__': unittest.main()
