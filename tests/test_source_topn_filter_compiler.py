"""Source-backed Top-N filters must never vanish into All-member filtering."""
import copy
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from powerbi_artifact_generator import (build_source_topn_filter, is_noop_tableau_filter, visual_filter_config)
from canonical_model_builder import normalize_filter


def fixture():
    sid = 'data-source-A'
    binding = {'source_id': sid, 'source_field_id': '[Customer]', 'field_name': 'Customer',
               'aggregation_token': 'none', 'binding_kind': 'FIELD', 'binding_status': 'PLANNED',
               'target_table': 'Fact', 'target_column': 'Customer'}
    filter_ = {'filter_class': 'categorical', 'included_values': None, 'members': [],
               'action_filter': None, 'target_strategy': 'POWER_BI_BASIC_FILTER',
               'migration_status': 'PLANNED', 'binding': binding,
               'group_filters': [
                   {'function': 'end', 'count': '5', 'end': 'top', 'units': 'records'},
                   {'function': 'order', 'direction': 'DESC', 'expression': 'SUM([Revenue])'},
                   {'function': 'level-members', 'level': '[none:Customer:nk]'},
               ]}
    axis = {'source_id': sid, 'source_field_id': '[Customer]', 'binding_kind': 'FIELD',
            'binding_status': 'PLANNED'}
    visual = {'source_visual_evidence': {'row_axis_components': [axis],
                'filters': [filter_]},
              'target_context': {'fields': [
                 {'source_id': sid, 'source_field_id': '[Revenue]', 'target_table': 'Fact',
                  'target_column': 'Revenue', 'mapping_status': 'PLANNED', 'source_datatype': 'real'}]}}
    return filter_, visual, {'tables': ['Fact']}

class TopNTests(unittest.TestCase):
    def test_generates_complete_pbir_ranked_subquery(self):
        filt, visual, semantic = fixture()
        self.assertFalse(is_noop_tableau_filter(filt))
        result = build_source_topn_filter(filt, visual, semantic)
        self.assertIsNotNone(result)
        self.assertEqual(result['type'], 'TopN')
        query = result['filter']['From'][0]['Expression']['Subquery']['Query']
        self.assertEqual(query['Top'], 5)
        self.assertEqual(query['OrderBy'][0]['Expression']['Aggregation']['Function'], 0)
        self.assertEqual(query['OrderBy'][0]['Direction'], 2)
        self.assertEqual(visual_filter_config(visual,semantic)['filters'][0]['type'],'TopN')

    def test_bottom_n_uses_ascending_rank(self):
        filt, visual, semantic = fixture()
        filt['group_filters'][0]['end'] = 'bottom'
        filt['group_filters'][1]['direction'] = 'ASC'
        result = build_source_topn_filter(filt, visual, semantic)
        self.assertEqual(result['filter']['From'][0]['Expression']['Subquery']['Query']['OrderBy'][0]['Direction'],1)

    def test_never_silently_discards_legacy_end_without_count(self):
        filt, visual, semantic = fixture()
        filt['group_filters'][0].pop('count')
        self.assertFalse(is_noop_tableau_filter(filt))
        self.assertIsNone(build_source_topn_filter(filt, visual, semantic))
        self.assertIsNone(visual_filter_config(visual, semantic))

    def test_rejects_cross_source_and_cross_table_measure(self):
        filt, visual, semantic = fixture()
        visual['target_context']['fields'][0]['target_table'] = 'Other'
        self.assertIsNone(build_source_topn_filter(filt,visual,semantic))
        visual['target_context']['fields'][0]['target_table'] = 'Fact'
        visual['target_context']['fields'][0]['source_id'] = 'another-source'
        self.assertIsNone(build_source_topn_filter(filt,visual,semantic))

    def test_rejects_missing_or_ambiguous_source_bindings(self):
        filt, visual, semantic = fixture()
        visual['target_context']['fields'] *= 2
        self.assertIsNone(build_source_topn_filter(filt,visual,semantic))
        visual['target_context']['fields'].pop()
        filt['group_filters'][1]['expression'] = 'WINDOW_SUM([Revenue])'
        self.assertIsNone(build_source_topn_filter(filt,visual,semantic))

    def test_rejects_topn_without_visual_category(self):
        filt, visual, semantic = fixture()
        visual['source_visual_evidence']['row_axis_components'] = []
        self.assertIsNone(build_source_topn_filter(filt,visual,semantic))

    def test_source_normalization_retains_count_and_rank_expression(self):
        definition={'attributes':{'class':'categorical'},'children':[
            {'tag':'groupfilter','attributes':{'function':'end','count':'8','end':'top','units':'records'},'children':[
                {'tag':'groupfilter','attributes':{'function':'order','direction':'DESC','expression':'SUM([Revenue])'},'children':[
                    {'tag':'groupfilter','attributes':{'function':'level-members','level':'[none:Customer:nk]'}}]}]}]}
        output=normalize_filter(definition)
        self.assertEqual(output['group_filters'][0]['count'],'8')
        self.assertEqual(output['group_filters'][1]['expression'],'SUM([Revenue])')

if __name__ == '__main__': unittest.main()
