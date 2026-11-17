import json
import os
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from metadata_extractor import formatted_text_runs, formatted_text_value
from powerbi_artifact_generator import (
    page_size,
    prepare_project,
    review_mark_chart_fallback,
    visual_json,
)


class FinalConsolidationTests(unittest.TestCase):
    def _templates(self, root: Path) -> tuple[Path, Path]:
        report = root / "Template.Report"
        semantic = root / "Template.SemanticModel"
        report.mkdir(parents=True)
        semantic.mkdir(parents=True)
        (report / "definition.pbir").write_text(
            json.dumps({"datasetReference": {"byPath": {"path": "old"}}}),
            encoding="utf-8",
        )
        # Simulate a Fabric-enabled starter template. Offline generation must
        # still remove these unless the opt-in flag is present.
        (report / ".platform").write_text("{}", encoding="utf-8")
        (semantic / ".platform").write_text("{}", encoding="utf-8")
        return report, semantic

    def test_offline_project_omits_platform_metadata_by_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            template_report, template_semantic = self._templates(root)
            out = root / "out"
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("TABLEAU_MIGRATION_FABRIC_METADATA", None)
                _, report, semantic = prepare_project(
                    "Workbook", out, template_report, template_semantic
                )
            self.assertFalse((report / ".platform").exists())
            self.assertFalse((semantic / ".platform").exists())

    def test_fabric_platform_metadata_is_explicit_opt_in(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            template_report, template_semantic = self._templates(root)
            out = root / "out"
            with patch.dict(
                os.environ,
                {"TABLEAU_MIGRATION_FABRIC_METADATA": "1"},
                clear=False,
            ):
                _, report, semantic = prepare_project(
                    "Workbook", out, template_report, template_semantic
                )
            self.assertTrue((report / ".platform").exists())
            self.assertTrue((semantic / ".platform").exists())

    def test_automatic_dashboard_uses_background_image_aspect_ratio(self):
        dashboard = {
            "source_layout": {
                "dashboard_size": {"sizing_mode": "automatic"}
            }
        }
        self.assertEqual(page_size(dashboard, (1460, 1080)), (1280, 947))

    def _shape_visual(self):
        return {
            "source_worksheet_name": "Custom Shape",
            "target_visual_type": "TABLE",
            "developer_review_required": True,
            "source_visual_evidence": {
                "rows": "[ds].[none:merchant_category:nk]",
                "columns": None,
                "mark_classes": ["Shape", "GanttBar"],
                "mark_encodings": [
                    {"channel": "TEXT", "source_column": "[ds].[sum:rank:qk]"},
                    {"channel": "TEXT", "source_column": "[ds].[none:merchant_category:nk]"},
                    {"channel": "SIZE", "source_column": "[ds].[usr:CY Volume:qk]"},
                    {"channel": "TEXT", "source_column": "[ds].[sum:total_volume:qk]"},
                ],
                "filters": [],
            },
            "target_context": {
                "fields": [
                    {
                        "source_field_id": "[merchant_category]",
                        "mapping_status": "PLANNED",
                        "target_table": "Merchants",
                        "target_column": "merchant_category",
                        "source_role": "dimension",
                    },
                    {
                        "source_field_id": "[rank]",
                        "mapping_status": "PLANNED",
                        "target_table": "Merchants",
                        "target_column": "rank",
                        "source_role": "measure",
                    },
                    {
                        "source_field_id": "[total_volume]",
                        "mapping_status": "PLANNED",
                        "target_table": "Merchants",
                        "target_column": "total_volume",
                        "source_role": "measure",
                    },
                ],
                "calculations": [
                    {
                        "source_calculation_id": "[CY Volume]",
                        "translation_status": "REVIEW_REQUIRED",
                    }
                ],
                "parameters": [],
            },
        }

    def test_shape_review_fallback_prefers_business_measure_over_rank_helper(self):
        visual = self._shape_visual()
        chart_type, state = review_mark_chart_fallback(
            visual,
            {"tables": {"Merchants": {}}, "calc_map": {}, "parameters": {}},
        )
        self.assertEqual(chart_type, "clusteredBarChart")
        self.assertEqual(
            state["Y"]["projections"][0]["queryRef"],
            "Sum(Merchants.total_volume)",
        )

    def test_shape_review_fallback_overrides_generic_table_render(self):
        visual = self._shape_visual()
        doc = visual_json(
            visual,
            {"x": 0, "y": 0, "z": 1, "height": 200, "width": 300, "tabOrder": 1},
            "visual-schema",
            {"tables": {"Merchants": {}}, "calc_map": {}, "parameters": {}},
        )
        self.assertIsNotNone(doc)
        self.assertEqual(doc["visual"]["visualType"], "clusteredBarChart")

    def test_tableau_formatted_text_sentinel_is_not_rendered(self):
        element = ET.fromstring(
            "<formatted-text><run>Total Volume</run><run>Æ</run><run>Day/Week</run></formatted-text>"
        )
        values = [item["text"] for item in formatted_text_runs(element)]
        self.assertEqual(values, ["Total Volume", " ", "Day/Week"])
        self.assertEqual(formatted_text_value(element), "Total Volume Day/Week")


if __name__ == "__main__":
    unittest.main()
