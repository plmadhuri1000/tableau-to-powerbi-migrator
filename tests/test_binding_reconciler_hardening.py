import json
from pathlib import Path
import tempfile
import unittest
from src.semantic_binding_contract import aggregate_index, aggregate_shelf_coverage, verified_measure_target
from src.visual_plan_reconciler import build_visual_status_lookup, reconcile_visual, save_json

class HardeningTests(unittest.TestCase):
    def setUp(self):
        self.record = dict(source_formula='{COUNTD([Row ID])}',translation_status='GENERATED',dax_expression='DISTINCTCOUNT(Orders[ID])',validation_status='PASS',object_type='MEASURE',table='Measures',name='Distinct')
        self.evidence = dict(rows='[ds].[ctd:Row ID:qk]',columns='',mark_encodings=[],filters=[])
    def test_malformed_encoding_is_never_authorized(self):
        self.evidence['mark_encodings'] = ['not an encoding']
        self.assertFalse(aggregate_shelf_coverage(self.evidence,'[Row ID]',aggregate_index([self.record])))
    def test_non_list_filters_are_never_authorized(self):
        self.evidence['filters'] = {'source_column':'ignored'}
        self.assertFalse(aggregate_shelf_coverage(self.evidence,'[Row ID]',aggregate_index([self.record])))
    def test_bad_target_names_are_rejected(self):
        target = {'table':'  ','name':'M','validation_status':'PASS'}
        self.assertFalse(verified_measure_target(target))
    def test_duplicate_keys_are_not_resolved_arbitrarily(self):
        lookup=build_visual_status_lookup([{'visual_key':'a','status':'PLANNED'},{'visual_key':'a','status':'UNSUPPORTED'}])
        self.assertEqual(lookup['a'],'REVIEW_REQUIRED')
    def test_malformed_review_reasons_not_turned_into_character_list(self):
        v={'status':'UNSUPPORTED','ai_status':'UNSUPPORTED','review_reasons':'NO_AXIS'}
        self.assertFalse(reconcile_visual(v))
        self.assertEqual(v['status'],'UNSUPPORTED')
    def test_invalid_json_does_not_replace_existing_file(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'plan.json';path.write_text('{"old":true}',encoding='utf-8')
            with self.assertRaises(ValueError):save_json(path,{'bad':float('nan')})
            self.assertEqual(json.loads(path.read_text()),{'old':True})
