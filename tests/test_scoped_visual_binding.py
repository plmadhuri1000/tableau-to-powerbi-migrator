"""Regression tests for multi-source Tableau shelf/mark binding resolution."""
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from powerbi_artifact_generator import binding_index, shelf_bindings, mark_bindings, source_shelf_binding


def source_field(source, target):
    return {"kind": "FIELD", "source_id": source, "source_field_id": "[Amount]",
            "source_field_name": "Amount", "target_table": target,
            "target_column": "Amount", "mapping_status": "PLANNED"}


class ScopedVisualBindingTests(unittest.TestCase):
    def setUp(self):
        self.visual = {
            "target_context": {"fields": [source_field("source-a", "Sales"),
                                            source_field("source-b", "Returns")]},
            "source_visual_evidence": {
                "rows": "[source-a].[sum:Amount:qk]",
                "columns": "[source-b].[sum:Amount:qk]",
                "mark_encodings": [{"channel": "SIZE", "source_column": "[source-b].[sum:Amount:qk]"}],
            },
        }

    def test_ambiguous_unscoped_lookup_rejected(self):
        index = binding_index(self.visual)
        self.assertNotIn("[Amount]", index)
        self.assertEqual(index[("source-a", "[Amount]")]["target_table"], "Sales")
        self.assertEqual(index[("source-b", "[Amount]")]["target_table"], "Returns")

    def test_shelf_binds_each_original_source(self):
        self.assertEqual(shelf_bindings(self.visual, "rows")[0][0]["target_table"], "Sales")
        self.assertEqual(shelf_bindings(self.visual, "columns")[0][0]["target_table"], "Returns")

    def test_mark_binds_correct_source(self):
        self.assertEqual(mark_bindings(self.visual, ("SIZE",))[0][0]["target_table"], "Returns")

    def test_unknown_source_does_not_take_other_source_binding(self):
        index = binding_index(self.visual)
        self.assertIsNone(source_shelf_binding(index, "[source-c].[sum:Amount:qk]"))

    def test_legacy_unique_unscoped_identity_supported(self):
        visual = {"target_context": {"fields": [source_field("", "Sales")]}}
        result = source_shelf_binding(binding_index(visual), "[source-a].[sum:Amount:qk]")
        self.assertEqual(result[0]["target_table"], "Sales")

    def test_source_qualified_single_entry_never_crosses_namespace(self):
        visual = {"target_context": {"fields": [source_field("source-a", "Sales")]}}
        self.assertIsNone(source_shelf_binding(binding_index(visual), "[source-b].[sum:Amount:qk]"))


if __name__ == "__main__":
    unittest.main()
