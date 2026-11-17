"""Regression: a WINDOW_AVG calculation can be reused in differently sorted sheets."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from dax_review_resolver import add_contextual_table_calc_candidates

class WindowCrossWorksheetTests(unittest.TestCase):
    def test_second_worksheet_computed_sort_blocks_proof(self):
        calc = {'source_calculation_id':'[MA]', 'source_calculation_name':'MA',
                'source_formula':'WINDOW_AVG(SUM([Sales]), -2, 0)',
                'translation_status':'REVIEW_REQUIRED',
                'referenced_fields':[{'target_reference':"'T'[Sales]"}]}
        axis = {'binding_kind':'FIELD','binding_status':'PLANNED',
                'source_role':'dimension','source_field_id':'[Order Date]',
                'aggregation_token':'tmn','source_datatype':'date',
                'target_table':'T','target_column':'Order Date'}
        def visual(name):
            return {'source_worksheet_name':name,
                    'source_visual_evidence':{'columns':'[ds].[tmn:Order Date:qk]',
                        'rows':'[ds].[usr:MA:qk]', 'column_axis':dict(axis),
                        'row_axis':{},'mark_encodings':[]}}
        dax={'workbooks':[{'workbook_name':'W','calculations':[calc]}]}
        vp={'workbooks':[{'workbook_name':'W','visuals':[visual('A'),visual('B')]}]}
        metadata={'workbooks':[{'workbook_name':'W','worksheets':[
            {'name':'B','definition':{'tag':'worksheet','children':[
                {'tag':'computed-sort','attributes':{'column':'[Order Date]',
                  'direction':'DESC','using':'[Sales]'}}]}}]}]}
        result=add_contextual_table_calc_candidates(dax,vp,metadata)
        self.assertEqual(len(result),1)
        self.assertFalse(result[0]['semantic_equivalence_proven'])
        self.assertEqual(result[0]['method'],'TABLEAU_WINDOW_AVG_PERIOD_REVIEW_DAX')
        self.assertFalse(calc['contextual_candidate']['semantic_equivalence_proven'])
    def test_different_grain_blocks_proof(self):
        calc = {'source_calculation_id':'[MA]', 'source_calculation_name':'MA',
                'source_formula':'WINDOW_AVG(SUM([Sales]), -2, 0)',
                'translation_status':'REVIEW_REQUIRED',
                'referenced_fields':[{'target_reference':"'T'[Sales]"}]}
        def visual(name, grain):
            return {'source_worksheet_name':name,
                    'source_visual_evidence':{'rows':'[ds].[usr:MA:qk]',
                        'column_axis':{'binding_kind':'FIELD','binding_status':'PLANNED',
                         'source_role':'dimension','aggregation_token':grain,
                         'target_table':'T','target_column':'Order Date'},
                        'mark_encodings':[]}}
        dax={'workbooks':[{'workbook_name':'W','calculations':[calc]}]}
        vp={'workbooks':[{'workbook_name':'W','visuals':[visual('A','tmn'),visual('B','yr')]}]}
        result=add_contextual_table_calc_candidates(dax,vp)
        self.assertEqual(result,[])
if __name__ == '__main__': unittest.main()
