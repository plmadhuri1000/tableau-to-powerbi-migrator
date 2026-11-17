import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import color_encoding_review as cer


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def make(root: Path, channel="COLOR", reason="NOT_NUMERIC_CHART_VALUE"):
    write(root / "generation" / "runtime_safe_artifact_review.json", {"visual_runtime_sanitization": {
        "calculation_bindings_removed": [{"visual": "V1", "calculation": "Status Text", "reason": reason}]}})
    write(root / "generation" / "dax_plan.json", {"workbooks": [{"calculations": [
        {"target_name": "Status Text", "source_calculation_id": "[Calculation_1]"}]}]})
    write(root / "planning" / "visual_plan.json", {"workbooks": [{"visuals": [{
        "source_worksheet_name": "V1",
        "source_visual_evidence": {"mark_encodings": [{"channel": channel, "source_column": "[ds].[usr:Calculation_1:nk]"}]}}]}]})


class ColorEncodingTests(unittest.TestCase):
    def test_color_encoded_text_calculation_creates_checklist_item(self):
        with tempfile.TemporaryDirectory() as tmp:
            make(Path(tmp))
            item = cer.build_color_encoding_item(tmp)
        self.assertEqual(item["issue_id"], "COLOR_ENCODING_REVIEW")
        self.assertEqual(item["affected_objects"], ["V1"])
        self.assertFalse(item["deployment_blocker"])
        self.assertIn("Field value", item["developer_action"])

    def test_non_color_channel_or_other_reason_creates_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            make(Path(tmp), channel="TEXT")
            self.assertIsNone(cer.build_color_encoding_item(tmp))
        with tempfile.TemporaryDirectory() as tmp:
            make(Path(tmp), reason="FILTER_ONLY_CALCULATION")
            self.assertIsNone(cer.build_color_encoding_item(tmp))

    def test_missing_files_are_safe(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(cer.build_color_encoding_item(tmp))


if __name__ == "__main__":
    unittest.main()
