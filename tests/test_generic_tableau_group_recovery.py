"""Source-driven categorical grouping and strict native chart promotion."""
import copy
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from tableau_group_recovery import recover_categorical_groups,bind_recovered_groups


def field_mappings():
    return [{'source_data_source_id':'ds-1','source_field_id':'[Product]',
             'target_table':'Fact', 'target_field_name':'Product', 'datatype':'string','status':'PLANNED'}]


def source_groups():
    return {'workbooks':[{'data_sources':[{'id':'ds-1','fields':[
        {'id':'[Group]', 'name':'Group by source rules',
         'calculation':{'attributes':{'class':'categorical-bin','column':'[Product]','default':'"Other"'},
                        'children':[{'tag':'bin','attributes':{'default-name':'false','value':'"A"'},
                                     'children':[{'tag':'value','text':'"One"'},{'tag':'value','text':'"T\\"wo"'}]},
                                    {'tag':'bin','attributes':{'default-name':'false','value':'"B"'},
                                     'children':[{'tag':'value','text':'"Three"'}]}]}}
        ]}]}]}


def visual():
    axis = {'source_id':'ds-1','source_field_id':'[Group]', 'binding_kind':'FIELD',
            'binding_status':'REVIEW_REQUIRED', 'target_table':None,'target_column':None}
    other={'source_id':'ds-1','source_field_id':'[Discount]', 'binding_kind':'FIELD',
           'binding_status':'PLANNED','target_table':'Fact','target_column':'Discount'}
    return {'visuals':[{'source_worksheet_name':'Test chart','visual_key':'V1',
             'status':'REVIEW_REQUIRED','review_reasons':['AXIS_TARGET_BINDING_MISSING'],
             'target_visual_type':'CLUSTERED_COLUMN_CHART',
             'target_context':{'fields':[{'kind':'FIELD','source_id':'ds-1','source_field_id':'[Group]',
                                          'mapping_status':'REVIEW_REQUIRED','target_table':None,'target_column':None}]},
             'source_visual_evidence':{'row_axis':other,'row_axis_components':[copy.deepcopy(other)],
                      'column_axis':axis,'column_axis_components':[copy.deepcopy(axis)],
                      'mark_classes':['Automatic'],'filters':[],'computed_sorts':[],'reference_lines':[]}}]}

class GroupTests(unittest.TestCase):
    def test_recover_member_to_group_mapping(self):
        results=recover_categorical_groups(source_groups(),field_mappings(),{'Fact'},set())
        self.assertEqual(len(results),1)
        group=results[0]
        self.assertEqual(group['planned_target_object_type'],'CALCULATED_COLUMN')
        self.assertIn("'Fact'[Product] IN",group['dax_expression'])
        self.assertIn('"Other"',group['dax_expression'])
        self.assertIn('"T""wo"',group['dax_expression'])

    def test_visual_promoted_only_after_exact_group_binding(self):
        groups=recover_categorical_groups(source_groups(),field_mappings(),{'Fact'},set())
        original=visual()
        plan=bind_recovered_groups(original,groups)
        output=plan['visuals'][0]
        self.assertEqual(original['visuals'][0]['status'],'REVIEW_REQUIRED')
        self.assertEqual(output['status'],'PLANNED')
        self.assertEqual(output['source_visual_evidence']['column_axis']['target_column'],groups[0]['target_name'])
        fields=output['target_context']['fields']
        self.assertEqual(len(fields),1)
        self.assertEqual(fields[0]['mapping_status'],'PLANNED')

    def test_active_filter_keeps_chart_in_review(self):
        groups=recover_categorical_groups(source_groups(),field_mappings(),{'Fact'},set())
        plan=visual();plan['visuals'][0]['source_visual_evidence']['filters']=[{'value':'X'}]
        self.assertEqual(bind_recovered_groups(plan,groups)['visuals'][0]['status'],'REVIEW_REQUIRED')

    def test_secondary_blocker_keeps_chart_in_review(self):
        groups=recover_categorical_groups(source_groups(),field_mappings(),{'Fact'},set())
        plan=visual();plan['visuals'][0]['review_reasons'].append('TABLE_CALC_UNPROVEN')
        self.assertEqual(bind_recovered_groups(plan,groups)['visuals'][0]['status'],'REVIEW_REQUIRED')

    def test_source_and_physical_lineage_must_be_unique(self):
        mappings=field_mappings()
        self.assertEqual(recover_categorical_groups(source_groups(),mappings,{'Elsewhere'},set()),[])
        self.assertEqual(recover_categorical_groups(source_groups(),mappings*2,{'Fact'},set()),[])

    def test_overlap_and_malformed_group_rejected(self):
        metadata=source_groups()
        bins=metadata['workbooks'][0]['data_sources'][0]['fields'][0]['calculation']['children']
        bins[1]['children'][0]['text']='"One"'
        self.assertEqual(recover_categorical_groups(metadata,field_mappings(),{'Fact'},set()),[])
        bins[1]['children'][0]['text']='bad unquoted literal'
        self.assertEqual(recover_categorical_groups(metadata,field_mappings(),{'Fact'},set()),[])

    def test_unproven_default_is_not_guessed(self):
        metadata=source_groups()
        attrs=metadata['workbooks'][0]['data_sources'][0]['fields'][0]['calculation']['attributes']
        attrs.pop('default')
        self.assertEqual(recover_categorical_groups(metadata,field_mappings(),{'Fact'},set()),[])

    def test_duplicate_source_ids_across_data_sources_rejected(self):
        metadata=source_groups()
        metadata['workbooks'][0]['data_sources'].append(copy.deepcopy(metadata['workbooks'][0]['data_sources'][0]))
        metadata['workbooks'][0]['data_sources'][1]['id']='ds-2'
        mapping=dict(field_mappings()[0],source_data_source_id='ds-2')
        self.assertEqual(recover_categorical_groups(metadata,field_mappings()+[mapping],{'Fact'},set()),[])

if __name__=='__main__':unittest.main()
