"""Generic period SUM-variance promotion must preserve metric and filter semantics."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from period_comparison import translate_period_sum_difference, add_period_comparison_candidates
from dax_review_resolver import safe_validated_candidate


def fields(metric='Profit', table='Orders'):
    return [
        {'source_field_id':'[Order Date]','source_id':'original', 'target_table':table,'target_reference':f"'{table}'[Order Date]"},
        {'source_field_id':f'[{metric}]','source_id':'original', 'target_table':table,'target_reference':f"'{table}'[{metric}]"},
    ]

def child(offset='', *, metric='Profit', table='Orders', parameter="'SelectedYear'[Value]"):
    return {
        'source_formula':f'IF YEAR([Order Date]) = [Parameters].[Year]{offset} THEN [{metric}] END',
        'referenced_fields':fields(metric,table),
        'referenced_parameters':[{'source_parameter_id':'[Year]', 'target_strategy':'POWER_BI_NUMERIC_PARAMETER', 'target_binding_status':'PLANNED','target_reference':parameter}],
        'translation_status':'REVIEW_REQUIRED',
    }

FORM='(SUM([CY]) - SUM([PY])) / SUM([PY])'

class PeriodSumVarianceTests(unittest.TestCase):
    def setUp(self):
        self.source={'[CY]':child(), '[PY]':child(' - 1')}
    def test_realistic_profit_variance(self):
        dax=translate_period_sum_difference({'source_formula':FORM},self.source)
        self.assertIsNotNone(dax)
        self.assertIn("SUM('Orders'[Profit])",dax)
        self.assertIn(' - 1',dax)
        self.assertTrue(dax.startswith('DIVIDE('))
    def test_promoted_when_only_inlined_dependencies_are_missing(self):
        calc={'source_calculation_id':'[Variance]','source_formula':FORM, 'translation_status':'REVIEW_REQUIRED',
              'dependencies':[{'source_calculation_id':'[CY]'}, {'source_calculation_id':'[PY]'}]}
        plan={'workbooks':[{'calculations':[dict(self.source['[CY]'],source_calculation_id='[CY]'),
                                           dict(self.source['[PY]'],source_calculation_id='[PY]'),calc]}]}
        self.assertEqual(len(add_period_comparison_candidates(plan)),1)
        self.assertEqual(calc['contextual_candidate']['inlined_dependency_ids'],['[CY]','[PY]'])
        self.assertTrue(safe_validated_candidate(calc,set())[0])
    def test_unrelated_dependency_still_blocks(self):
        calc={'source_calculation_id':'[Variance]','source_formula':FORM,'translation_status':'REVIEW_REQUIRED',
              'dependencies':[{'source_calculation_id':'[CY]'}, {'source_calculation_id':'[PY]'}, {'source_calculation_id':'[UnresolvedLOD]'}]}
        plan={'workbooks':[{'calculations':[dict(v,source_calculation_id=k) for k,v in self.source.items()]+[calc]}]}
        add_period_comparison_candidates(plan)
        self.assertFalse(safe_validated_candidate(calc,set())[0])
    def test_rejects_wrong_denominator(self):
        self.assertIsNone(translate_period_sum_difference({'source_formula':'(SUM([CY])-SUM([PY]))/SUM([Other])'},self.source))
    def test_rejects_identical_periods(self):
        self.source['[PY]']=child()
        self.assertIsNone(translate_period_sum_difference({'source_formula':FORM},self.source))
    def test_rejects_different_metric(self):
        self.source['[PY]']=child(' - 1',metric='Sales')
        self.assertIsNone(translate_period_sum_difference({'source_formula':FORM},self.source))
    def test_rejects_different_table(self):
        self.source['[PY]']=child(' - 1',table='Other')
        self.assertIsNone(translate_period_sum_difference({'source_formula':FORM},self.source))
    def test_rejects_different_parameter_binding(self):
        self.source['[PY]']=child(' - 1',parameter="'OtherYear'[Value]")
        self.assertIsNone(translate_period_sum_difference({'source_formula':FORM},self.source))
    def test_rejects_unbound_parameter(self):
        self.source['[PY]']['referenced_parameters']=[]
        self.assertIsNone(translate_period_sum_difference({'source_formula':FORM},self.source))
    def test_rejects_different_source_identity(self):
        self.source['[PY]']['referenced_fields']=[dict(f,source_id='different') for f in self.source['[PY]']['referenced_fields']]
        self.assertIsNone(translate_period_sum_difference({'source_formula':FORM},self.source))

if __name__=='__main__':unittest.main()
