"""Protect safe per-workbook resume and cooperative dashboard termination."""
import hashlib
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import migration_lifecycle as lifecycle
import run_control
from run_manifest import RunManifest


class LifecycleControlsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.output = self.root / 'output'
        self.output.mkdir()
        self.input = self.root / 'input'
        self.input.mkdir()
        self.files = [self.input / 'a.twb', self.input / 'b.twb']
        for file in self.files:
            file.write_text(file.name)
        self.folder = self.output / 'test_run'
        self.manifest = RunManifest(self.folder, self.files, total_stages=20)
        self.manifest.start_workbook('a', self.files[0], self.folder / 'a')
        self.manifest.complete_workbook('a')

    def test_resume_preserves_completed_and_requires_original_files(self):
        prior = lifecycle.resume_manifest(self.folder, self.files)
        self.assertEqual([p.name for p in lifecycle.unfinished_workbooks(prior, self.files)], ['b.twb'])
        reopened = RunManifest.reopen(self.folder, prior)
        self.assertEqual(reopened.data['workbooks']['a']['status'], 'COMPLETED')
        self.files[1].write_text('changed')
        with self.assertRaisesRegex(ValueError, 'content changed'):
            lifecycle.resume_manifest(self.folder, self.files)

    def test_resume_rejects_changed_staging(self):
        with self.assertRaisesRegex(ValueError, 'differ'):
            lifecycle.resume_manifest(self.folder, self.files[:1])
        self.manifest.start_workbook('b', self.files[1], self.folder / 'b')
        self.manifest.complete_workbook('b')
        self.manifest.finish_run()
        with self.assertRaisesRegex(ValueError, 'complete'):
            lifecycle.resume_manifest(self.folder, self.files)

    def test_controlled_stop_request(self):
        flag = self.output / 'run_stop.stop'
        state = {'pid': 123, 'stop_file': str(flag), 'result_path': str(self.output/'receipt.json')}
        with patch.object(run_control, 'status', return_value={**state, 'state': 'RUNNING'}):
            run_control.request_end(self.root)
        self.assertTrue(lifecycle.stop_requested(flag))
        with patch.object(run_control, 'status', return_value={'state': 'SUCCEEDED'}):
            with self.assertRaises(RuntimeError):
                run_control.request_end(self.root)

    def test_resume_start_validates_before_spawning_process(self):
        with self.assertRaises(RuntimeError):
            run_control.start(self.root, resume_run=self.output/'other_run')
        with patch('run_control.subprocess.Popen') as popen:
            popen.return_value.pid = 12345
            state = run_control.start(self.root, resume_run=self.folder)
        self.assertIn('--resume-run', state['command'])
        self.assertIn('--stop-file', state['command'])
        self.assertEqual(state['resume_run'], str(self.folder.resolve()))


if __name__ == '__main__':
    unittest.main()
