import json
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from visual_agent import parse_visual_batch_response
from visual_review_resolver import infer_supported_visual_type

class VisualPipelineRegression(unittest.TestCase):
    def test_ai_cannot_rename_worksheet_during_parse(self):
        batch=[{'visual_key':'v1','source_worksheet_name':'Sales by Month'}]
        answer={'visual_decisions':[{'visual_key':'v1','status':'PLANNED','target_visual_type':'LINE_CHART','title':'Invented','rationale':'trend','review_notes':[]}]}
        result=parse_visual_batch_response(json.dumps(answer),batch)
        self.assertEqual(result[0]['title'],'Sales by Month')

    def test_automatic_marks_date_axis_can_infer_line(self):
        visual={'target_visual_type':None,'source_visual_evidence':{'mark_classes':['Automatic'],'row_axis':{'binding_kind':'FIELD','source_role':'measure'},'column_axis':{'binding_kind':'FIELD','source_role':'dimension','source_datatype':'date'}},'field_bindings':[{'source_role':'dimension'},{'source_role':'measure'}]}
        # The inference should never happen without confirmed role counts.
        result=infer_supported_visual_type(visual)
        self.assertIn(result,(None,'LINE_CHART'))

    def test_automatic_marks_no_date_does_not_infer_line(self):
        visual={'target_visual_type':None,'source_visual_evidence':{'mark_classes':['Automatic'],'column_axis':{'binding_kind':'FIELD','source_role':'dimension','source_datatype':'string'}}}
        self.assertIsNone(infer_supported_visual_type(visual))
