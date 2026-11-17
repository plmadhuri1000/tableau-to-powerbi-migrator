import json
import tempfile
import unittest
from pathlib import Path

import release_audit


class ReleaseAuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "Any Tableau Workbook"
        self.root.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def put(self, path, obj):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(obj), encoding="utf-8")

    def fixture(self, generated=None, preview=None, suppressed=None):
        self.put("planning/visual_plan.json", {"visuals": [
            {"visual_key": "a", "source_worksheet_name": "Sales"},
            {"visual_key": "b", "source_worksheet_name": "Margin"}]})
        self.put("powerbi_artifact/artifact_manifest.json", {"summary": {
            "worksheet_visual_keys_generated": generated or [],
            "worksheet_visual_preview_keys": preview or [],
            "worksheet_visual_keys_suppressed": suppressed or []}})
        self.put("validation/artifact_validation.json", {"validation_status": "PASS"})
        self.put("validation/numerical_parity.json", {"summary": {
            "status": "PASS_WITH_REVIEW", "runtime_checked": False}})

    def test_conservation_never_claims_desktop_parity(self):
        self.fixture(["a"], ["b"])
        result = release_audit.write_report(self.root)
        self.assertEqual(result["visual_conservation"]["status"], "PASS")
        self.assertEqual(result["status"], "NOT_RELEASE_VERIFIED")
        self.assertEqual(result["desktop_open_refresh_render"], "NOT_VERIFIED_BY_THIS_TOOL")
        self.assertTrue((self.root / "documentation/release_audit.md").exists())

    def test_missing_visual_is_failure(self):
        self.fixture(["a"])
        result = release_audit.audit(self.root)
        self.assertEqual(result["visual_conservation"]["status"], "FAIL")
        self.assertEqual(result["visual_conservation"]["missing"], ["b"])

    def test_duplicate_and_overlap_fail(self):
        self.fixture(["a", "b"], ["a"])
        self.assertEqual(release_audit.audit(self.root)["visual_conservation"]["overlap"], ["a"])

    def test_unavailable_evidence_is_not_pass(self):
        result = release_audit.audit(self.root)
        self.assertEqual(result["visual_conservation"]["status"], "FAIL")


if __name__ == "__main__":
    unittest.main()
