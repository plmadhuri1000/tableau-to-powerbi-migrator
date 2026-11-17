import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import report_builder as rb
import run_control as rc


class MultipleWorkbookProgressTests(unittest.TestCase):
    def test_second_workbook_resets_stage_counter(self):
        log = '[1/20] Discovery\n[20/20] Numerical Parity Validation\n[1/20] Discovery\n[7/20] Review\n'
        p = rb.multi_workbook_progress(log, 2)
        self.assertEqual((p['workbook_number'], p['current']), (2, 7))
        self.assertEqual((p['completed'], p['total']), (26, 40))

    def test_first_workbook_stage_20_is_not_entire_run(self):
        p = rb.multi_workbook_progress('[20/20] Numerical Parity Validation', 2)
        self.assertEqual(p['total'], 40)
        self.assertLess(p['completed'], p['total'])

    def test_manifest_has_precedence_and_uses_actual_workbook(self):
        manifest = {'inputs': [{'name':'a'}, {'name':'b'}], 'workbooks': {
            'a': {'status':'COMPLETED', 'completed_stages':[{}]*20},
            'b': {'status':'RUNNING', 'current_stage':{'number':3,'name':'Metadata'},
                  'completed_stages':[{},{}]}}}
        p = rb.multi_workbook_progress('[20/20] Old workbook', 2, manifest)
        self.assertEqual((p['workbook_number'],p['current'],p['completed']), (2,3,22))
        self.assertEqual(p['workbook_name'], 'b')

    def test_finished_workbook_does_not_claim_process_exit(self):
        manifest = {'inputs':[{'name':'a'}], 'workbooks':{
            'a':{'status':'COMPLETED','completed_stages':[{}]*20}}}
        p = rb.multi_workbook_progress('', 1, manifest)
        self.assertEqual(p['completed'], 19)
        self.assertFalse(p['finished'])

    def test_run_manifest_lookup_does_not_choose_old_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); (root/'output'/'old').mkdir(parents=True)
            (root/'output'/'new').mkdir()
            now=datetime.now(timezone.utc)
            (root/'output'/'old'/'run_manifest.json').write_text(json.dumps({
                'started_at':'2020-01-01T00:00:00+00:00'}))
            (root/'output'/'new'/'run_manifest.json').write_text(json.dumps({
                'started_at':now.isoformat(),'inputs':[]}))
            self.assertIsNotNone(rc.active_run_manifest(root, {'started_at':now.isoformat()}))
            self.assertIsNone(rc.active_run_manifest(root, {'started_at':'2022-01-01T00:00:00+00:00'}))
