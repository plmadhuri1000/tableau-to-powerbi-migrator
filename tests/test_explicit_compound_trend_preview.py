"""A compound Tableau shelf may be previewed only from exact emitted aggregates."""
import unittest
from src.powerbi_artifact_generator import exact_compound_aggregate_trend_state


class ExplicitCompoundTrendTests(unittest.TestCase):
    def _case(self):
        source = '[source].[sum:Calculation_A:qk]'
        source_b = '[source].[sum:Calculation_B:qk]'
        def calc(ref, name):
            return {
                'raw_expression': ref,
                'source_field_id': '[' + name + ']',
                'binding_kind': 'CALCULATION',
                'aggregation_token': 'sum',
            }
        visual = {'source_visual_evidence': {
            'rows': f'({source} + {source_b})',
            'row_axis_components': [calc(source, 'Calculation_A'), calc(source_b, 'Calculation_B')],
            'column_axis': {'binding_kind':'FIELD','source_field_id':'[Order Date]',
                            'source_datatype':'date', 'target_table':'Orders',
                            'target_column':'Order Date','aggregation_token':'wk'},
            'mark_classes': ['Automatic'], 'filters': [],
        }}
        semantic = {'tables': {'Orders'},
            'date_part_map': {('Orders','Order Date','wk'): {'table':'Orders','column':'Order Date__TableauWeek'}},
            'aggregate_calc_map': {
                ('[Calculation_A]','sum'):{'table':'Measures','name':'A'},
                ('[Calculation_B]','sum'):{'table':'Measures','name':'B'}},
            'calc_map': {}, 'parameters': {},
        }
        return visual,semantic

    def test_two_validated_aggregates_make_line_preview(self):
        visual, semantic = self._case()
        state=exact_compound_aggregate_trend_state(visual,semantic)
        self.assertIsNotNone(state)
        self.assertEqual(len(state['Y']['projections']),2)
        self.assertEqual(state['Category']['projections'][0]['queryRef'],'Orders.Order Date__TableauWeek')

    def test_unresolved_metric_blocks_preview(self):
        visual,semantic=self._case()
        del semantic['aggregate_calc_map'][('[Calculation_B]','sum')]
        self.assertIsNone(exact_compound_aggregate_trend_state(visual,semantic))

    def test_active_filter_blocks_preview(self):
        visual,semantic=self._case()
        visual['source_visual_evidence']['filters']=[{'filter_class':'categorical'}]
        self.assertIsNone(exact_compound_aggregate_trend_state(visual,semantic))

    def test_math_or_unknown_mark_blocks_preview(self):
        visual,semantic=self._case()
        visual['source_visual_evidence']['rows']=visual['source_visual_evidence']['rows'].replace(' + ', ' / ')
        self.assertIsNone(exact_compound_aggregate_trend_state(visual,semantic))
        visual,semantic=self._case()
        visual['source_visual_evidence']['mark_classes']=['Line','Circle']
        self.assertIsNone(exact_compound_aggregate_trend_state(visual,semantic))

if __name__ == '__main__': unittest.main()
