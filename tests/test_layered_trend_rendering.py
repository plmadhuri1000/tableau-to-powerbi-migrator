"""An approved layered trend preview must render as a bound line chart, not a KPI card."""
import unittest
import sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import powerbi_artifact_generator as g


class LayeredTrendRenderingTests(unittest.TestCase):
    def sample(self):
        def member(name):
            return {
                "raw_expression": f"[src].[sum:{name}:qk]",
                "source_field_id": f"[{name}]",
                "binding_kind": "CALCULATION",
                "aggregation_token": "sum",
            }
        visual = {
            "target_visual_type": "LINE_CHART",
            "target_title": "Trend",
            "developer_review_required": True,
            "_compound_series_review_preview": True,
            "_partial_review_preview": True,
            "source_visual_evidence": {
                "rows": "([src].[Multiple Values] + [src].[usr:Aux:qk])",
                "compound_row_axis": True,
                "mark_classes": ["Line", "Circle"],
                "column_axis": {
                    "binding_kind": "FIELD", "source_field_id": "[Event Date]",
                    "target_table": "Fact", "target_column": "Event Date",
                    "source_datatype": "date", "aggregation_token": "mn",
                },
                "filters": [{"filter_class": "categorical",
                             "binding": {"special_field": "Measure Names"},
                             "member_bindings": [member("A"), member("B")]}],
            },
        }
        semantic = {
            "tables": {"Fact"}, "calc_map": {}, "parameters": {},
            "date_part_map": {("Fact", "Event Date", "mn"): {"table": "Fact", "column": "Month"}},
            "aggregate_calc_map": {
                ("[A]", "sum"): {"table": "Measures", "name": "A Total"},
                ("[B]", "sum"): {"table": "Measures", "name": "B Total"},
            },
        }
        pos = {"x": 0, "y": 0, "z": 0, "height": 200, "width": 300, "tabOrder": 0}
        return visual, semantic, pos

    def test_uses_all_selected_series_and_date_grain(self):
        visual, semantic, pos = self.sample()
        with patch.object(g, "visual_filter_config", return_value={}):
            payload = g.visual_json(visual, pos, "https://example.org/visual.schema.json", semantic)
        self.assertIsNotNone(payload)
        self.assertEqual(payload["visual"]["visualType"], "lineChart")
        state = payload["visual"]["query"]["queryState"]
        self.assertEqual(len(state["Y"]["projections"]), 2)
        self.assertEqual(state["Category"]["projections"][0]["queryRef"], "Fact.Month")
        self.assertIn("PREVIEW - REVIEW REQUIRED", str(payload))

    def test_incomplete_series_never_falls_back_to_arbitrary_metric(self):
        visual, semantic, pos = self.sample()
        del semantic["aggregate_calc_map"][("[B]", "sum")]
        with patch.object(g, "visual_filter_config", return_value={}):
            payload = g.visual_json(visual, pos, "https://example.org/visual.schema.json", semantic)
        self.assertIsNone(payload)


if __name__ == "__main__":
    unittest.main()
