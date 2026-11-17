"""Regression contracts for safe source-authored native visual recovery."""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from tableau_field_parameter_recovery import (
    parse_case_fields, identify_field_parameters, field_parameter_tmdl,
    field_parameter_query_state, bind_field_parameter_visuals,
)
from kpi_text_recovery import recover_kpi_text_measures
from topn_semantic_recovery import recover_rank_measure
from powerbi_artifact_generator import column_projection


SOURCE='connection-dynamic'
PARAM='[Choose Dimension]'
DIM='[Calculation_100]'
METRIC='[Calculation_200]'


def synthetic_case():
    model_fields=[dict(source_data_source_id=SOURCE, source_field_id='['+field+']',
                       target_table='Orders',target_field_name=field,
                       datatype='string',status='PLANNED') for field in ('Region','Category')]
    parameter=dict(source_parameter_id=PARAM,source_parameter_name='View By',
                   datatype='string',domain_type='list',default_value='Region',
                   allowed_values=['Region','Category'],target_binding_status='PLANNED',
                   target_table='Parameter_View_By',target_column='Value')
    calculations=[dict(source_data_source_id=SOURCE,source_calculation_id=DIM,
                  source_formula='CASE [Parameters].[Choose Dimension] WHEN "Region" THEN [Region] WHEN "Category" THEN [Category] END'),
                  dict(source_data_source_id=SOURCE,source_calculation_id=METRIC,
                  source_formula='SUM([Amount])',target_name='Aggregate Metric',
                  dax_expression="SUM('Orders'[Amount])",translation_status='GENERATED')]
    visual=dict(visual_key='V001',status='REVIEW_REQUIRED',source_visual_evidence=dict(
        rows=f'[{SOURCE}].[none:Calculation_100:nk]',
        columns=f'[{SOURCE}].[pcto:usr:Calculation_200:qk]',
        filters=[],computed_sorts=[],reference_lines=[],tooltip_sheet_references=[],
        mark_classes=['Automatic'],mark_encodings=[
            dict(channel='TEXT',source_column=f'[{SOURCE}].[sum:Amount:qk]'),
            dict(channel='COLOR',source_column='[Parameters].[Choose Dimension]')]))
    metric=dict(source_calculation_id=METRIC,target_name='Aggregate Metric',
                dax_expression="SUM('Orders'[Amount])",translation_status='GENERATED')
    return calculations, [visual], model_fields, [parameter], [metric]


class FieldParameterContract(unittest.TestCase):
    def get_specs(self,data=None):
        d=data if data is not None else synthetic_case()
        return identify_field_parameters(*d, {'Orders'})

    def test_case_has_exact_parameter_choices(self):
        self.assertEqual(parse_case_fields('CASE [Parameters].[Choice] WHEN "A" THEN [Region] WHEN \'B\' THEN [Category] END'),
                         ('[Choice]', [('A','[Region]'),('B','[Category]')]))
        self.assertIsNone(parse_case_fields('CASE [Parameters].[Choice] WHEN "A" THEN [Region] WHEN "A" THEN [Category] END'))
        self.assertIsNone(parse_case_fields('CASE [Parameters].[Choice] WHEN "A" THEN [Region] ELSE [Category] END'))

    def test_exact_selector_produces_one_native_spec(self):
        specs=self.get_specs()
        self.assertEqual(set(specs),{'V001'})
        self.assertEqual([e['column'] for e in specs['V001']['entries']],['Region','Category'])
        out=bind_field_parameter_visuals({'visuals':synthetic_case()[1]},specs)
        self.assertEqual(out['visuals'][0]['status'],'PLANNED')
        self.assertEqual(out['visuals'][0]['target_visual_type'],'CLUSTERED_BAR_CHART')

    def test_missing_parameter_choice_never_promoted(self):
        d=synthetic_case();d[3][0]['allowed_values']=['Region','Category','Customer']
        self.assertEqual(self.get_specs(d),{})

    def test_cross_source_binding_never_promoted(self):
        d=synthetic_case();d[2][0]['source_data_source_id']='other-source'
        self.assertEqual(self.get_specs(d),{})

    def test_extra_filter_never_promoted(self):
        d=synthetic_case();d[1][0]['source_visual_evidence']['filters']=[{'filter_class':'numeric'}]
        self.assertEqual(self.get_specs(d),{})

    def test_field_parameter_model_and_visual_use_same_identity(self):
        specs=self.get_specs();spec=specs['V001']
        text=field_parameter_tmdl(synthetic_case()[3][0],spec['entries'],[],
                     lambda _:[],lambda s:s,lambda:'00000000-0000-0000-0000-000000000000')
        self.assertIn('extendedProperty ParameterMetadata = {"version":3,"kind":2}',text)
        self.assertIn('NAMEOF(\'Orders\'[Region])',text)
        self.assertIn('NAMEOF(\'Orders\'[Category])',text)
        self.assertIn('partition Parameter_View_By = calculated',text)
        state=field_parameter_query_state(spec,column_projection,
                   lambda s: {'field':{'Measure':{'Expression':{'SourceRef':{'Entity':'Measures'}},'Property':'Share'}},
                              'queryRef':'Measures.Share','nativeQueryRef':'Share'})
        self.assertEqual(state['Category']['fieldParameters'][0]['length'],2)
        self.assertEqual(state['Category']['fieldParameters'][0]['parameterExpr']['Column']['Property'],'Value')

    def test_no_ambiguous_dynamic_field(self):
        d=synthetic_case();d[2].append(copy.deepcopy(d[2][0]))
        self.assertEqual(self.get_specs(d),{})


if __name__=='__main__':
    unittest.main()
