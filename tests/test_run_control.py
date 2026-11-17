import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import run_control as rc


class RunControlTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "output").mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_no_state_means_none(self):
        self.assertEqual(rc.status(self.root)["state"], "NONE")

    def test_start_writes_state_and_log(self):
        cmd = [sys.executable, "-c", "print('hello from run')"]
        state = rc.start(self.root, command=cmd)
        self.assertTrue(Path(state["log"]).exists())
        for _ in range(50):
            if rc.status(self.root)["state"] == "SUCCEEDED":
                break
            time.sleep(0.1)
        self.assertEqual(rc.status(self.root)["state"], "SUCCEEDED")
        self.assertIn("hello from run", rc.read_log_tail(state["log"]))

    def test_failed_command_records_exit_code(self):
        state = rc.start(self.root, command=[sys.executable, "-c", "import sys; sys.exit(7)"])
        for _ in range(50):
            if rc.status(self.root)["state"] != "RUNNING":
                break
            time.sleep(0.1)
        result = rc.status(self.root)
        self.assertEqual(result["state"], "FAILED")
        self.assertEqual(result["exit_code"], 7)

    def test_missing_receipt_is_interrupted(self):
        (self.root / "output" / rc.STATE_FILE).write_text(json.dumps({
            "pid": 99999999,
            "result_path": str(self.root / "output" / "never-written.json"),
        }), encoding="utf-8")
        self.assertEqual(rc.status(self.root)["state"], "INTERRUPTED")

    def test_refuses_second_start_while_running(self):
        cmd = [sys.executable, "-c", "import time; time.sleep(5)"]
        state = rc.start(self.root, command=cmd)
        try:
            with self.assertRaises(RuntimeError):
                rc.start(self.root, command=cmd)
        finally:
            import os, signal
            try:
                os.kill(state["pid"], signal.SIGTERM)
            except OSError:
                pass

    def test_corrupt_state_is_ignored(self):
        (self.root / "output" / rc.STATE_FILE).write_text("{not json", encoding="utf-8")
        self.assertEqual(rc.status(self.root)["state"], "NONE")

    def test_log_tail_bounds_large_logs(self):
        path = self.root / 'large.log'
        path.write_text('old\n' * 150000 + 'latest\nend\n', encoding='utf-8')
        self.assertEqual(rc.read_log_tail(path, 2), 'latest\nend')
        self.assertEqual(rc.read_log_tail('', 2), '')

    def test_log_tail_missing_file(self):
        self.assertEqual(rc.read_log_tail(self.root / "missing.log"), "")


if __name__ == "__main__":
    unittest.main()
