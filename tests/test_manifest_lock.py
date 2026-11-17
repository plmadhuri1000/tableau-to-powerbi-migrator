import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import run_manifest as rm


class ManifestLockTests(unittest.TestCase):
    def test_a_temporarily_locked_manifest_is_written_after_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "run_manifest.json"
            real_replace = Path.replace
            calls = {"n": 0}

            def flaky(self, dest):
                calls["n"] += 1
                if calls["n"] <= 2:
                    raise PermissionError("locked")
                return real_replace(self, dest)

            with mock.patch.object(Path, "replace", flaky), mock.patch("time.sleep", lambda s: None):
                rm._atomic_json_write(target, {"ok": True})
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"ok": True})
            self.assertEqual(calls["n"], 3)

    def test_a_permanently_locked_manifest_falls_back_to_a_direct_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "run_manifest.json"

            def always_locked(self, dest):
                raise PermissionError("locked")

            with mock.patch.object(Path, "replace", always_locked), mock.patch("time.sleep", lambda s: None):
                rm._atomic_json_write(target, {"state": "recorded"})
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"state": "recorded"})


if __name__ == "__main__":
    unittest.main()
