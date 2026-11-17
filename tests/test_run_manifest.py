import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from run_manifest import RunManifest


class RunManifestTests(unittest.TestCase):
    def test_manifest_tracks_stages_and_completion(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            input_path = root / "book.twb"
            input_path.write_text("<workbook/>", encoding="utf-8")
            output = root / "output"
            output.mkdir()

            manifest = RunManifest(output, [input_path], total_stages=19)
            workbook_output = output / "book"
            workbook_output.mkdir()
            manifest.start_workbook("book", input_path, workbook_output)
            manifest.stage_started("book", 1, "Discovery")
            manifest.stage_started("book", 2, "Metadata Extraction")
            manifest.complete_workbook("book")
            manifest.set_ai_summary({"policy_version": "3.0", "call_count": 4})
            manifest.finish_run()

            payload = json.loads((output / "run_manifest.json").read_text())
            self.assertEqual(payload["run_status"], "COMPLETED")
            self.assertEqual(payload["summary"]["completed_workbook_count"], 1)
            workbook = payload["workbooks"]["book"]
            self.assertEqual(workbook["status"], "COMPLETED")
            self.assertEqual(len(workbook["completed_stages"]), 2)
            self.assertIsNone(workbook["current_stage"])
            self.assertEqual(len(payload["inputs"][0]["sha256"]), 64)
            self.assertEqual(payload["ai"]["policy_version"], "3.0")
            self.assertEqual(payload["ai"]["call_count"], 4)

    def test_manifest_records_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            input_path = root / "book.twb"
            input_path.write_text("<workbook/>", encoding="utf-8")
            output = root / "output"
            output.mkdir()

            manifest = RunManifest(output, [input_path], total_stages=19)
            manifest.start_workbook("book", input_path, output / "book")
            manifest.stage_started("book", 3, "Canonical Model")
            manifest.fail_workbook("book", ValueError("broken"))
            manifest.finish_run()

            payload = json.loads((output / "run_manifest.json").read_text())
            self.assertEqual(payload["run_status"], "COMPLETED_WITH_FAILURES")
            self.assertEqual(payload["workbooks"]["book"]["error"]["type"], "ValueError")


if __name__ == "__main__":
    unittest.main()
