import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from powerbi_artifact_generator import (
    build_calculation_scalar_filter,
    build_categorical_basic_filter,
    csv_table_tmdl,
    is_auxiliary_overlay_entry,
    page_size,
    parameter_slicer_json,
    placement_position,
    query_state,
    shelf_ref,
    is_full_page_coordinate_scaffold,
    visual_title,
    visual_filter_config,
    image_payload_dimensions,
    prepare_project,
)
from best_effort_artifact_builder import prepare_filter_for_artifact
from visual_agent import assemble_visual_plan


class VisualFidelityTests(unittest.TestCase):
    def _semantic(self):
        return {
            "tables": {"Orders": {}},
            "calc_map": {
                "[Support Calc]": {"table": "Measures", "name": "Support Calc"},
                "[KPI Calc]": {"table": "Measures", "name": "KPI Calc"},
            },
            "parameters": {},
        }


    def test_ai_cannot_rename_source_worksheet(self):
        source = {
            "visual_key": "V001",
            "source_worksheet_name": "Sheet 12",
            "source_visual_evidence": {},
            "target_context": {},
            "review_reasons": [],
        }
        ai = {
            "status": "PLANNED",
            "target_visual_type": "TABLE",
            "title": "Average Discount by Order Year",
            "rationale": "AI suggestion",
            "review_notes": [],
        }
        planned = assemble_visual_plan(source, ai)
        self.assertEqual(planned["target_title"], "Sheet 12")
        self.assertEqual(planned["ai_suggested_title"], "Average Discount by Order Year")

    def test_review_chart_keeps_explicit_shelf_measure(self):
        visual = {
            "developer_review_required": True,
            "source_visual_evidence": {
                "columns": "[ds].[tmn:Order Date:qk]",
                "rows": "[ds].[sum:Sales:qk]",
                "mark_encodings": [],
            },
            "target_context": {
                "fields": [
                    {
                        "source_field_id": "[Order Date]",
                        "mapping_status": "PLANNED",
                        "target_table": "Orders",
                        "target_column": "Order Date",
                        "source_role": "dimension",
                    },
                    {
                        "source_field_id": "[Sales]",
                        "mapping_status": "PLANNED",
                        "target_table": "Orders",
                        "target_column": "Sales",
                        "source_role": "measure",
                    },
                ],
                "calculations": [
                    {
                        "source_calculation_id": "[Support Calc]",
                        "translation_status": "GENERATED",
                    }
                ],
                "parameters": [],
            },
        }

        state = query_state(visual, "lineChart", self._semantic())
        y_refs = [item["queryRef"] for item in state["Y"]["projections"]]

        self.assertEqual(y_refs, ["Sum(Orders.Sales)"])

    def test_measure_names_chart_prefers_marks_card_measure(self):
        visual = {
            "developer_review_required": True,
            "source_visual_evidence": {
                "columns": "[ds].[:Measure Names]",
                "rows": "[ds].[none:Sub-Category:nk]",
                "mark_encodings": [
                    {
                        "channel": "SIZE",
                        "source_column": "[ds].[usr:KPI Calc:qk]",
                    }
                ],
            },
            "target_context": {
                "fields": [
                    {
                        "source_field_id": "[Sub-Category]",
                        "mapping_status": "PLANNED",
                        "target_table": "Orders",
                        "target_column": "Sub-Category",
                        "source_role": "dimension",
                    }
                ],
                "calculations": [
                    {
                        "source_calculation_id": "[KPI Calc]",
                        "translation_status": "GENERATED",
                    },
                    {
                        "source_calculation_id": "[Support Calc]",
                        "translation_status": "GENERATED",
                    },
                ],
                "parameters": [],
            },
        }

        state = query_state(visual, "clusteredBarChart", self._semantic())
        y_refs = [item["queryRef"] for item in state["Y"]["projections"]]

        self.assertEqual(y_refs, ["Measures.KPI Calc"])


    def test_table_uses_text_mark_measure_before_context_fallback(self):
        visual = {
            "source_visual_evidence": {
                "rows": "[ds].[yr:Order Date:ok]",
                "columns": None,
                "mark_encodings": [
                    {
                        "channel": "TEXT",
                        "source_column": "[ds].[avg:Discount:qk]",
                    }
                ],
            },
            "target_context": {
                "fields": [
                    {
                        "source_field_id": "[Order Date]",
                        "mapping_status": "PLANNED",
                        "target_table": "Orders",
                        "target_column": "Order Date",
                        "source_role": "dimension",
                    },
                    {
                        "source_field_id": "[Discount]",
                        "mapping_status": "PLANNED",
                        "target_table": "Orders",
                        "target_column": "Discount",
                        "source_role": "measure",
                    },
                ],
                "calculations": [],
                "parameters": [],
            },
        }

        state = query_state(visual, "tableEx", self._semantic())
        refs = [item["queryRef"] for item in state["Values"]["projections"]]

        self.assertEqual(
            refs,
            ["Orders.Order Date", "Average(Orders.Discount)"],
        )

    def test_tableau_worksheet_name_is_preserved_exactly(self):
        visual = {
            "source_worksheet_name": "Sheet 12",
            "target_title": "Average Discount by Order Year",
        }
        self.assertEqual(visual_title(visual), "Sheet 12")

    def test_tableau_worksheet_capitalization_is_preserved_exactly(self):
        visual = {
            "source_worksheet_name": "sales trend",
            "target_title": "Sales Trend",
        }
        self.assertEqual(visual_title(visual), "sales trend")

    def test_date_helper_uses_physical_csv_column_when_target_is_renamed(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "orders.csv"
            csv_path.write_text(
                "OrderDateRaw\n2026-01-15\n",
                encoding="utf-8",
            )
            tmdl = csv_table_tmdl(
                "Orders",
                [
                    {
                        "target_field_name": "Order Date",
                        "source_physical_column": "OrderDateRaw",
                        "datatype": "date",
                        "role": "dimension",
                    }
                ],
                csv_path,
                [],
                date_parts=[
                    {
                        "source_column": "Order Date",
                        "helper_column": "Order Date__TableauYear",
                        "datatype": "integer",
                        "kind": "YEAR",
                    }
                ],
            )

        self.assertIn('Record.Field(_, "OrderDateRaw")', tmdl)
        self.assertIn("column 'Order Date__TableauYear'", tmdl)

    def test_dashboard_page_size_preserves_source_aspect_ratio(self):
        dashboard = {
            "source_layout": {
                "dashboard_size": {
                    "max_width": 1024,
                    "max_height": 768,
                }
            }
        }
        self.assertEqual(page_size(dashboard), (1280, 960))

    def test_normalized_tableau_coordinates_scale_to_normalized_page(self):
        pos = placement_position(
            {
                "x": 50000,
                "y": 25000,
                "width": 25000,
                "height": 50000,
            },
            1280,
            960,
            3,
            1024,
            768,
        )
        self.assertAlmostEqual(pos["x"], 640.0)
        self.assertAlmostEqual(pos["y"], 240.0)
        self.assertAlmostEqual(pos["width"], 320.0)
        self.assertAlmostEqual(pos["height"], 480.0)

    def test_title_hidden_wide_table_overlay_is_review_gated(self):
        overlay = {
            "target_visual_type": "TABLE",
            "_dashboard_show_title": False,
        }
        left_chart = {"target_visual_type": "CLUSTERED_BAR_CHART"}
        right_chart = {"target_visual_type": "CLUSTERED_BAR_CHART"}
        overlay_pos = {"x": 10, "y": 450, "width": 1240, "height": 120}
        left_pos = {"x": 0, "y": 430, "width": 620, "height": 500}
        right_pos = {"x": 620, "y": 430, "width": 620, "height": 500}
        entries = [
            (overlay, overlay_pos),
            (left_chart, left_pos),
            (right_chart, right_pos),
        ]

        self.assertTrue(
            is_auxiliary_overlay_entry(
                overlay, overlay_pos, entries, 1280, 960
            )
        )

    def test_parameter_control_generates_slicer_bound_to_parameter_table(self):
        semantic = {
            "parameters": {
                "[Parameter 1]": {
                    "source_parameter_id": "[Parameter 1]",
                    "source_parameter_name": "kpi",
                    "target_table": "Parameter_kpi",
                    "target_column": "Value",
                    "datatype": "string",
                    "default_value": "Sales",
                }
            }
        }
        control = {
            "source_parameter_id": "[Parameter 1]",
            "mode": "compact",
            "custom_title": True,
            "title_text": "Metric",
        }
        pos = {
            "x": 10,
            "y": 20,
            "z": 1000,
            "width": 240,
            "height": 60,
            "tabOrder": 1000,
        }
        doc = parameter_slicer_json(
            control,
            pos,
            "visual-schema",
            semantic,
        )

        self.assertIsNotNone(doc)
        self.assertEqual(doc["visual"]["visualType"], "slicer")
        projection = doc["visual"]["query"]["queryState"]["Values"]["projections"][0]
        self.assertEqual(projection["queryRef"], "Parameter_kpi.Value")
        self.assertIn("general", doc["visual"]["objects"])
        title = doc["visual"]["visualContainerObjects"]["title"][0]
        self.assertEqual(
            title["properties"]["text"]["expr"]["Literal"]["Value"],
            "'Metric'",
        )


    def test_month_date_shelf_uses_materialized_tableau_month_helper(self):
        visual = {
            "source_visual_evidence": {
                "columns": "[ds].[tmn:Order Date:qk]",
                "rows": "[ds].[sum:Sales:qk]",
                "mark_encodings": [],
            },
            "target_context": {
                "fields": [
                    {
                        "source_field_id": "[Order Date]",
                        "mapping_status": "PLANNED",
                        "target_table": "Orders",
                        "target_column": "Order Date",
                        "source_role": "dimension",
                    },
                    {
                        "source_field_id": "[Sales]",
                        "mapping_status": "PLANNED",
                        "target_table": "Orders",
                        "target_column": "Sales",
                        "source_role": "measure",
                    },
                ],
                "calculations": [],
                "parameters": [],
            },
        }
        semantic = self._semantic()
        semantic["date_part_map"] = {
            ("Orders", "Order Date", "tmn"): {
                "table": "Orders",
                "column": "Order Date__TableauMonth",
                "datatype": "date",
            }
        }

        state = query_state(visual, "lineChart", semantic)
        x_refs = [item["queryRef"] for item in state["Category"]["projections"]]
        self.assertEqual(x_refs, ["Orders.Order Date__TableauMonth"])

    def test_year_categorical_filter_uses_year_helper_and_integer_literals(self):
        source_filter = {
            "filter_class": "categorical",
            "target_strategy": "POWER_BI_BASIC_FILTER",
            "migration_status": "PLANNED",
            "members": [2016, 2017],
            "binding": {
                "binding_kind": "FIELD",
                "binding_status": "PLANNED",
                "target_table": "Orders",
                "target_column": "Order Date",
                "source_datatype": "date",
                "aggregation_token": "yr",
            },
        }
        semantic = {
            "date_part_map": {
                ("Orders", "Order Date", "yr"): {
                    "table": "Orders",
                    "column": "Order Date__TableauYear",
                    "datatype": "integer",
                }
            }
        }

        generated = build_categorical_basic_filter(source_filter, semantic)
        self.assertIsNotNone(generated)
        self.assertEqual(
            generated["field"]["Column"]["Property"],
            "Order Date__TableauYear",
        )
        values = generated["filter"]["Where"][0]["Condition"]["In"]["Values"]
        self.assertEqual(
            values,
            [
                [{"Literal": {"Value": "2016L"}}],
                [{"Literal": {"Value": "2017L"}}],
            ],
        )

    def test_safe_categorical_field_filter_is_materialized(self):
        source_filter = {
            "filter_class": "categorical",
            "target_strategy": "POWER_BI_BASIC_FILTER",
            "migration_status": "PLANNED",
            "members": ["Consumer"],
            "binding": {
                "binding_kind": "FIELD",
                "binding_status": "PLANNED",
                "target_table": "Orders",
                "target_column": "Segment",
                "source_datatype": "string",
            },
        }

        generated = build_categorical_basic_filter(source_filter)

        self.assertIsNotNone(generated)
        self.assertEqual(generated["type"], "Categorical")
        condition = generated["filter"]["Where"][0]["Condition"]["In"]
        self.assertEqual(
            condition["Values"],
            [[{"Literal": {"Value": "'Consumer'"}}]],
        )

    def test_review_calculation_filter_is_materialized_as_measure_filter(self):
        source_filter = {
            "filter_class": "categorical",
            "target_strategy": "POWER_BI_BASIC_FILTER",
            "migration_status": "REVIEW_REQUIRED",
            "members": [True],
            "group_functions": ["member"],
            "binding": {
                "binding_kind": "CALCULATION",
                "binding_status": "REVIEW_REQUIRED",
                "source_field_id": "[Top Bottom]",
                "source_datatype": "boolean",
                "target_reference": "[Top Bottom]",
            },
        }
        dax_lookup = {
            "top bottom": {
                "source_calculation_id": "[Top Bottom]",
                "target_name": "Top Bottom",
                "dax_expression": "[Rank] <= 5",
            }
        }

        prepared = prepare_filter_for_artifact(source_filter, dax_lookup)
        self.assertIsNotNone(prepared)
        self.assertEqual(prepared["target_strategy"], "POWER_BI_ADVANCED_FILTER")
        self.assertTrue(prepared["binding"]["artifact_dax_available"])

        semantic = {
            "calc_map": {
                "[Top Bottom]": {
                    "table": "MigrationMeasures",
                    "name": "Top Bottom",
                }
            }
        }
        generated = build_calculation_scalar_filter(prepared, semantic)
        self.assertIsNotNone(generated)
        self.assertEqual(generated["type"], "Advanced")
        comparison = generated["filter"]["Where"][0]["Condition"]["Comparison"]
        self.assertEqual(comparison["ComparisonKind"], 0)
        self.assertEqual(
            comparison["Left"]["Measure"]["Property"],
            "Top Bottom",
        )
        self.assertEqual(comparison["Right"], {"Literal": {"Value": "true"}})

    def test_nested_tableau_usr_token_resolves_calculation_identity(self):
        self.assertEqual(
            shelf_ref("[ds].[win:usr:Calculation_123:qk]"),
            ("[Calculation_123]", "win"),
        )

    def test_multirow_card_prefers_text_marks_over_context_scaffolds(self):
        visual = {
            "source_visual_evidence": {
                "rows": None,
                "columns": None,
                "mark_encodings": [
                    {"channel": "TEXT", "source_column": "[ds].[usr:KPI Calc:qk]"}
                ],
            },
            "target_context": {
                "fields": [],
                "calculations": [
                    {
                        "source_calculation_id": "[KPI Calc]",
                        "translation_status": "GENERATED",
                    },
                    {
                        "source_calculation_id": "[Support Calc]",
                        "translation_status": "GENERATED",
                    },
                ],
                "parameters": [],
            },
        }
        state = query_state(visual, "multiRowCard", self._semantic())
        refs = [item["queryRef"] for item in state["Values"]["projections"]]
        self.assertEqual(refs, ["Measures.KPI Calc"])

    def test_full_page_constant_scatter_is_detected_as_coordinate_scaffold(self):
        visual = {
            "target_visual_type": "SCATTER_CHART",
            "source_visual_evidence": {
                "mark_encodings": [],
                "filters": [],
                "row_axis": {
                    "binding_kind": "CALCULATION",
                    "source_calculation_id": "[X]",
                },
                "column_axis": {
                    "binding_kind": "CALCULATION",
                    "source_calculation_id": "[Y]",
                },
            },
        }
        semantic = {
            "calc_map": {
                "[X]": {"dax_expression": "1080"},
                "[Y]": {"dax_expression": "1460"},
            }
        }
        pos = {"x": 0, "y": 0, "width": 1280, "height": 720}
        self.assertTrue(
            is_full_page_coordinate_scaffold(visual, pos, 1280, 720, semantic)
        )

        # The AI planner may correctly leave a pure background scaffold
        # unclassified. Source axis evidence is sufficient for deterministic
        # scaffold detection.
        visual["target_visual_type"] = None
        self.assertTrue(
            is_full_page_coordinate_scaffold(visual, pos, 1280, 720, semantic)
        )


    def test_explicit_tableau_all_filter_is_noop_not_review_failure(self):
        visual = {
            "source_visual_evidence": {
                "filters": [
                    {
                        "filter_class": "categorical",
                        "included_values": None,
                        "members": [],
                        "group_filters": [
                            {
                                "function": "level-members",
                                "member": None,
                                "action_filter": None,
                            }
                        ],
                        "action_filter": None,
                    }
                ]
            }
        }
        self.assertEqual(
            visual_filter_config(visual, self._semantic()),
            {"filters": []},
        )


    def test_png_dimensions_are_read_without_external_library(self):
        # Minimal PNG signature + IHDR width/height bytes. The helper only
        # needs the standard header to recover intrinsic dimensions.
        payload = (
            b"\x89PNG\r\n\x1a\n"
            + b"\x00\x00\x00\x0dIHDR"
            + (1427).to_bytes(4, "big")
            + (1055).to_bytes(4, "big")
        )
        self.assertEqual(image_payload_dimensions(payload), (1427, 1055))

    def test_prepare_project_is_offline_first_by_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report_template = root / "Template.Report"
            semantic_template = root / "Template.SemanticModel"
            report_template.mkdir()
            semantic_template.mkdir()
            (report_template / ".platform").write_text("{}", encoding="utf-8")
            (semantic_template / ".platform").write_text("{}", encoding="utf-8")
            (report_template / "definition.pbir").write_text(
                '{"datasetReference": {}}', encoding="utf-8"
            )

            with patch.dict("os.environ", {"TABLEAU_MIGRATION_FABRIC_METADATA": ""}):
                _, report, semantic = prepare_project(
                    "Offline Workbook",
                    root / "out",
                    report_template,
                    semantic_template,
                )

            self.assertFalse((report / ".platform").exists())
            self.assertFalse((semantic / ".platform").exists())



if __name__ == "__main__":
    unittest.main()

# Additional regression: report materialization must not depend exclusively on
# AI target_context when canonical shelf/filter evidence already resolves the
# fields needed by a Tableau view.
def _test_evidence_only_text_mark_binding(self):
    visual = {
        "source_visual_evidence": {
            "rows": "[ds].[yr:Order Date:ok]",
            "columns": None,
            "row_axis": {
                "binding_kind": "FIELD",
                "binding_status": "PLANNED",
                "source_field_id": "[Order Date]",
                "field_name": "Order Date",
                "target_table": "Orders",
                "target_column": "Order Date",
                "source_role": "dimension",
                "source_datatype": "date",
            },
            "mark_encodings": [
                {
                    "channel": "TEXT",
                    "source_column": "[ds].[avg:Discount:qk]",
                }
            ],
            "filters": [
                {
                    "binding": {
                        "binding_kind": "FIELD",
                        "binding_status": "PLANNED",
                        "source_field_id": "[Discount]",
                        "field_name": "Discount",
                        "target_table": "Orders",
                        "target_column": "Discount",
                        "source_role": "measure",
                        "source_datatype": "real",
                    }
                }
            ],
        },
        # Deliberately incomplete AI context: canonical evidence must recover
        # the bindings needed to render this worksheet.
        "target_context": {"fields": [], "calculations": [], "parameters": []},
    }

    state = query_state(visual, "tableEx", self._semantic())
    refs = [item["queryRef"] for item in state["Values"]["projections"]]
    self.assertEqual(
        refs,
        ["Orders.Order Date", "Average(Orders.Discount)"],
    )


VisualFidelityTests.test_evidence_only_text_mark_binding = _test_evidence_only_text_mark_binding
