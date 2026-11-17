"""Generic Tableau period patterns: explicit null branches and comparison safety."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from period_comparison import (translate_period_aggregate,
    translate_wrapped_period_aggregate, translate_period_distinct_count_difference, translate_direct_period_ratio)

FIELDS = [
    {'source_field_id':'[Order Date]', 'target_table':'Orders','target_reference':"'Orders'[Order Date]"},
    {'source_field_id':'[Customer ID]', 'target_table':'Orders','target_reference':"'Orders'[Customer ID]"},
]
PARAMS = [{'source_parameter_id':'[Year]', 'target_strategy':'POWER_BI_NUMERIC_PARAMETER',
    'target_binding_status':'PLANNED', 'target_reference':"'Year'[Value]"}]
def child(offset='', *, date='Order Date', param='Year', arg='Customer ID', fields=None):
    return {'source_formula':f'IF YEAR([{date}]) = [Parameters].[{param}]{offset} THEN [{arg}] ELSE NULL END',
            'referenced_fields': FIELDS if fields is None else fields,
            'referenced_parameters':PARAMS}

class PeriodSafetyTests(unittest.TestCase):
    def test_explicit_else_null_period_aggregate(self):
        expr='COUNTD(IF YEAR([Order Date]) = [Parameters].[Year] THEN [Customer ID] ELSE NULL END)'
        dax=translate_period_aggregate(expr,FIELDS,PARAMS)
        self.assertIn('DISTINCTCOUNTNOBLANK',dax)

    def test_explicit_else_null_wrapped_aggregate(self):
        lookup={'[CY]':child()}
        dax=translate_wrapped_period_aggregate({'source_formula':'COUNTD([CY])'},lookup)
        self.assertIn('DISTINCTCOUNTNOBLANK',dax)

    def test_comparison_matching_periods(self):
        lookup={'[CY]':child(), '[PY]':child(' - 1')}
        outer={'source_formula':'(COUNTD([CY])-COUNTD([PY]))/COUNTD([PY])'}
        self.assertIn('DIVIDE',translate_period_distinct_count_difference(outer,lookup))

    def test_direct_ratio_with_else_null(self):
        formula = ('SUM(IF YEAR([Order Date]) = [Parameters].[Year] THEN [Customer ID] ELSE NULL END) / '
                   'COUNTD(IF YEAR([Order Date]) = [Parameters].[Year] THEN [Customer ID] ELSE NULL END)')
        self.assertIn('DIVIDE', translate_direct_period_ratio({
            'source_formula': formula, 'referenced_fields': FIELDS,
            'referenced_parameters': PARAMS
        }))

    def test_same_period_rejected(self):
        lookup={'[CY]':child(), '[PY]':child()}
        self.assertIsNone(translate_period_distinct_count_difference(
            {'source_formula':'(COUNTD([CY])-COUNTD([PY]))/COUNTD([PY])'},lookup))

    def test_different_underlying_columns_rejected(self):
        fields=FIELDS + [{'source_field_id':'[Order ID]','target_table':'Orders','target_reference':"'Orders'[Order ID]"}]
        lookup={'[CY]':child(), '[PY]':child(' - 1',arg='Order ID',fields=fields)}
        self.assertIsNone(translate_period_distinct_count_difference(
            {'source_formula':'(COUNTD([CY])-COUNTD([PY]))/COUNTD([PY])'},lookup))

    def test_different_physical_binding_rejected(self):
        other=[dict(FIELDS[0],target_table='Other',target_reference="'Other'[Order Date]"),
               dict(FIELDS[1],target_table='Other',target_reference="'Other'[Customer ID]")]
        lookup={'[CY]':child(), '[PY]':child(' - 1',fields=other)}
        self.assertIsNone(translate_period_distinct_count_difference(
            {'source_formula':'(COUNTD([CY])-COUNTD([PY]))/COUNTD([PY])'},lookup))

if __name__=='__main__':unittest.main()
