import json
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from artifact_validator import validate_plan_coverage
from dax_review_resolver import add_contextual_table_calc_candidates
from powerbi_artifact_generator import (
    VISUAL_TYPES,
    build_report,
    query_state,
    shelf_items,
    visual_sort_definition,
    constant_reference_line_specs,
    registered_image_visual_json,
)
from canonical_model_builder import extract_computed_sorts, extract_reference_lines


class Workbook3AdvancedCapabilitiesTests(unittest.TestCase):
    def test_compound_tableau_shelf_expression_is_split_into_bindings(self):
        value = "([ds].[sum:Sales:qk] + [ds].[usr:Calc:qk])"
        self.assertEqual(
            shelf_items(value),
            ["[ds].[sum:Sales:qk]", "[ds].[usr:Calc:qk]"],
        )

    def test_new_visual_types_are_mapped(self):
        self.assertEqual(VISUAL_TYPES["SCATTER_CHART"], "scatterChart")
        self.assertEqual(VISUAL_TYPES["FILLED_MAP"], "filledMap")
        self.assertEqual(
            VISUAL_TYPES["LINE_AND_CLUSTERED_COLUMN_CHART"],
            "lineClusteredColumnComboChart",
        )

    def test_scatter_query_state_uses_xy_size_and_category(self):
        semantic = {
            "tables": {"T": {}},
            "parameters": {},
            "date_part_map": {},
            "calc_map": {
                "[MarginCalc]": {
                    "table": "MigrationMeasures",
                    "name": "Margin %",
                    "object_type": "MEASURE",
                }
            },
        }
        visual = {
            "source_visual_evidence": {
                "rows": "[ds].[usr:MarginCalc:qk]",
                "columns": "[ds].[avg:Discount:qk]",
                "mark_encodings": [
                    {"channel": "SIZE", "source_column": "[ds].[sum:Sales:qk]"},
                    {"channel": "TEXT", "source_column": "[ds].[none:Sub-Category:nk]"},
                ],
            },
            "target_context": {
                "fields": [
                    {
                        "kind": "FIELD",
                        "source_field_id": "[Discount]",
                        "source_role": "measure",
                        "target_table": "T",
                        "target_column": "Discount",
                        "mapping_status": "PLANNED",
                    },
                    {
                        "kind": "FIELD",
                        "source_field_id": "[Sales]",
                        "source_role": "measure",
                        "target_table": "T",
                        "target_column": "Sales",
                        "mapping_status": "PLANNED",
                    },
                    {
                        "kind": "FIELD",
                        "source_field_id": "[Sub-Category]",
                        "source_role": "dimension",
                        "target_table": "T",
                        "target_column": "Sub-Category",
                        "mapping_status": "PLANNED",
                    },
                ],
                "calculations": [
                    {
                        "kind": "CALCULATION",
                        "source_calculation_id": "[MarginCalc]",
                        "source_role": "measure",
                        "source_datatype": "real",
                        "translation_status": "GENERATED",
                    }
                ],
                "parameters": [],
            },
        }
        state = query_state(visual, "scatterChart", semantic)
        self.assertIsNotNone(state)
        self.assertIn("X", state)
        self.assertIn("Y", state)
        self.assertIn("Size", state)
        self.assertIn("Category", state)

    def test_table_calc_candidates_are_contextual_and_review_only(self):
        dax_plan = {
            "workbooks": [
                {
                    "workbook_name": "W",
                    "calculations": [
                        {
                            "source_calculation_id": "[YoY]",
                            "source_calculation_name": "YoY",
                            "source_formula": "(SUM([Sales]) - LOOKUP(SUM([Sales]), -1)) / LOOKUP(SUM([Sales]), -1)",
                            "translation_status": "REVIEW_REQUIRED",
                            "referenced_fields": [{"target_reference": "'T'[Sales]"}],
                        },
                        {
                            "source_calculation_id": "[Cum]",
                            "source_calculation_name": "Cumulative %",
                            "source_formula": "RUNNING_SUM(SUM([Sales])) / TOTAL(SUM([Sales]))",
                            "translation_status": "REVIEW_REQUIRED",
                            "referenced_fields": [{"target_reference": "'T'[Sales]"}],
                        },
                        {
                            "source_calculation_id": "[MA]",
                            "source_calculation_name": "Moving Average",
                            "source_formula": "WINDOW_AVG(SUM([Sales]), -2, 0)",
                            "translation_status": "REVIEW_REQUIRED",
                            "referenced_fields": [{"target_reference": "'T'[Sales]"}],
                        },
                    ],
                }
            ]
        }
        visual_plan = {
            "workbooks": [
                {
                    "workbook_name": "W",
                    "visuals": [
                        {
                            "source_worksheet_name": "Yearly",
                            "source_visual_evidence": {
                                "rows": "[ds].[sum:Sales:qk]",
                                "columns": "[ds].[yr:Order Date:ok]",
                                "column_axis": {
                                    "binding_kind": "FIELD",
                                    "binding_status": "PLANNED",
                                    "source_field_id": "[Order Date]",
                                    "aggregation_token": "yr",
                                    "source_datatype": "date",
                                    "target_table": "T",
                                    "target_column": "Order Date",
                                    "target_reference": "'T'[Order Date]",
                                },
                                "row_axis": {
                                    "binding_kind": "FIELD",
                                    "binding_status": "PLANNED",
                                    "source_field_id": "[Sales]",
                                    "aggregation_token": "sum",
                                    "source_role": "measure",
                                    "target_table": "T",
                                    "target_column": "Sales",
                                    "target_reference": "'T'[Sales]",
                                },
                                "mark_encodings": [
                                    {"channel": "TEXT", "source_column": "[ds].[usr:YoY:qk]"}
                                ],
                            },
                        },
                        {
                            "source_worksheet_name": "Pareto",
                            "source_visual_evidence": {
                                "rows": "([ds].[sum:Sales:qk] + [ds].[usr:Cum:qk])",
                                "columns": "[ds].[none:Sub-Category:nk]",
                                "column_axis": {
                                    "binding_kind": "FIELD",
                                    "binding_status": "PLANNED",
                                    "source_field_id": "[Sub-Category]",
                                    "aggregation_token": "none",
                                    "source_datatype": "string",
                                    "target_table": "T",
                                    "target_column": "Sub-Category",
                                    "target_reference": "'T'[Sub-Category]",
                                },
                                "row_axis": {"binding_kind": "UNRESOLVED"},
                                "mark_encodings": [],
                            },
                        },
                        {
                            "source_worksheet_name": "Trend",
                            "source_visual_evidence": {
                                "rows": "([ds].[sum:Sales:qk] + [ds].[usr:MA:qk])",
                                "columns": "[ds].[tmn:Order Date:qk]",
                                "column_axis": {
                                    "binding_kind": "FIELD",
                                    "binding_status": "PLANNED",
                                    "source_field_id": "[Order Date]",
                                    "aggregation_token": "tmn",
                                    "source_datatype": "date",
                                    "target_table": "T",
                                    "target_column": "Order Date",
                                    "target_reference": "'T'[Order Date]",
                                },
                                "row_axis": {"binding_kind": "UNRESOLVED"},
                                "mark_encodings": [],
                            },
                        },
                    ],
                }
            ]
        }
        metadata = {
            "workbooks": [
                {
                    "definition_file": "W.twb",
                    "worksheets": [
                        {
                            "name": "Pareto",
                            "definition": {
                                "tag": "worksheet",
                                "children": [
                                    {
                                        "tag": "computed-sort",
                                        "attributes": {
                                            "column": "[ds].[none:Sub-Category:nk]",
                                            "direction": "DESC",
                                            "using": "[ds].[sum:Sales:qk]",
                                        },
                                    }
                                ],
                            },
                        }
                    ],
                }
            ]
        }
        added = add_contextual_table_calc_candidates(dax_plan, visual_plan, metadata)
        self.assertEqual(len(added), 3)
        by_name = {x["source_calculation_name"]: x for x in added}
        self.assertIn("TableauYear", by_name["YoY"]["dax_expression"])
        self.assertIn("__PreviousPeriod", by_name["YoY"]["dax_expression"])
        self.assertIn("< __CurrentPeriod", by_name["YoY"]["dax_expression"])
        self.assertIn("TOPN(3", by_name["Moving Average"]["dax_expression"])
        self.assertIn("ALLSELECTED('T'[Sub-Category])", by_name["Cumulative %"]["dax_expression"])
        self.assertTrue(by_name["YoY"]["semantic_equivalence_proven"])
        self.assertTrue(by_name["Moving Average"]["semantic_equivalence_proven"])
        # Pareto promotion additionally requires materialized data to prove
        # that the explicit measure sort contains no ambiguous aggregate ties.
        self.assertFalse(by_name["Cumulative %"]["semantic_equivalence_proven"])
        # Semantic truth stays review-required; only the candidate is added.
        self.assertTrue(
            all(c["translation_status"] == "REVIEW_REQUIRED" for c in dax_plan["workbooks"][0]["calculations"])
        )

    def test_empty_source_dashboard_page_is_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "Report"
            review = []
            result = build_report(
                report,
                {
                    "visuals": [],
                    "dashboards": [
                        {
                            "source_dashboard_name": "Home",
                            "status": "PLANNED",
                            "source_layout": {
                                "dashboard_size": {
                                    "min_width": 1200,
                                    "min_height": 1000,
                                    "max_width": 1200,
                                    "max_height": 1000,
                                },
                                "worksheet_placements": [],
                                "parameter_controls": [],
                            },
                        }
                    ],
                },
                {"page": "page-schema", "visual": "visual-schema", "pages": "pages-schema"},
                {"tables": {}, "parameters": {}, "calc_map": {}, "date_part_map": {}},
                review,
            )
            # The source page is kept first; open review items add a "Review required" page after it.
            self.assertEqual(result["pages"], 2)
            pages_root = report / "definition" / "pages"
            order = json.loads((pages_root / "pages.json").read_text())["pageOrder"]
            page = json.loads((pages_root / order[0] / "page.json").read_text())
            self.assertEqual(page["displayName"], "Home")
            review_page = json.loads((pages_root / order[1] / "page.json").read_text())
            self.assertEqual(review_page["displayName"], "Review required")
            self.assertTrue(any(x.get("code") == "SOURCE_DASHBOARD_EMPTY_CONTENT_REVIEW" for x in review))


    def test_tableau_sort_and_reference_line_evidence_is_preserved(self):
        definition = {
            "tag": "worksheet",
            "children": [
                {
                    "tag": "computed-sort",
                    "attributes": {
                        "column": "[ds].[none:Sub-Category:nk]",
                        "direction": "DESC",
                        "using": "[ds].[sum:Sales:qk]",
                    },
                },
                {
                    "tag": "reference-line",
                    "attributes": {
                        "axis-column": "[ds].[usr:Cumulative:qk]",
                        "formula": "constant",
                        "value": "0.8",
                        "scope": "per-pane",
                    },
                },
            ],
        }
        sorts = extract_computed_sorts(definition)
        refs = extract_reference_lines(definition)
        self.assertEqual(sorts[0]["direction"], "DESC")
        self.assertEqual(sorts[0]["using"], "[ds].[sum:Sales:qk]")
        self.assertEqual(refs[0]["value"], "0.8")

    def test_powerbi_sort_definition_uses_tableau_computed_sort(self):
        semantic = {"tables": {"T": {}}, "parameters": {}, "date_part_map": {}, "calc_map": {}}
        visual = {
            "source_visual_evidence": {
                "computed_sorts": [
                    {
                        "direction": "DESC",
                        "using_binding": {
                            "binding_kind": "FIELD",
                            "source_field_id": "[Sales]",
                            "source_role": "measure",
                            "target_table": "T",
                            "target_column": "Sales",
                            "aggregation_token": "sum",
                        },
                    }
                ]
            }
        }
        sort = visual_sort_definition(visual, semantic)
        self.assertEqual(sort["sort"][0]["direction"], "Descending")
        field = sort["sort"][0]["field"]
        self.assertEqual(field["Aggregation"]["Expression"]["Column"]["Property"], "Sales")

    def test_yearly_growth_keeps_sales_axis_and_yoy_as_tooltip(self):
        semantic = {
            "tables": {"T": {}},
            "parameters": {},
            "date_part_map": {},
            "calc_map": {
                "[YoY]": {
                    "table": "MigrationMeasures",
                    "name": "YoY Sales Growth",
                    "object_type": "MEASURE",
                }
            },
        }
        visual = {
            "source_visual_evidence": {
                "columns": "[ds].[none:Year:nk]",
                "rows": "[ds].[sum:Sales:qk]",
                "mark_encodings": [
                    {"channel": "TEXT", "source_column": "[ds].[usr:YoY:qk]"}
                ],
            },
            "target_context": {
                "fields": [
                    {
                        "kind": "FIELD",
                        "source_field_id": "[Year]",
                        "source_role": "dimension",
                        "target_table": "T",
                        "target_column": "Year",
                        "mapping_status": "PLANNED",
                    },
                    {
                        "kind": "FIELD",
                        "source_field_id": "[Sales]",
                        "source_role": "measure",
                        "target_table": "T",
                        "target_column": "Sales",
                        "mapping_status": "PLANNED",
                    },
                ],
                "calculations": [
                    {
                        "kind": "CALCULATION",
                        "source_calculation_id": "[YoY]",
                        "source_calculation_name": "YoY Sales Growth",
                        "source_role": "measure",
                        "translation_status": "GENERATED",
                    }
                ],
                "parameters": [],
            },
        }
        state = query_state(visual, "clusteredColumnChart", semantic)
        self.assertIn("Sum(T.Sales)", state["Y"]["projections"][0]["queryRef"])
        self.assertEqual(
            state["Tooltips"]["projections"][0]["queryRef"],
            "MigrationMeasures.YoY Sales Growth",
        )

    def test_reference_helper_is_only_created_for_combo_chart(self):
        plan = {
            "visuals": [
                {
                    "visual_key": "V1",
                    "target_visual_type": "LINE_AND_CLUSTERED_COLUMN_CHART",
                    "source_visual_evidence": {
                        "reference_lines": [{"formula": "constant", "value": "0.8"}]
                    },
                },
                {
                    "visual_key": "V2",
                    "target_visual_type": "SCATTER_CHART",
                    "source_visual_evidence": {
                        "reference_lines": [{"formula": "constant", "value": "0"}]
                    },
                },
            ]
        }
        specs = constant_reference_line_specs(plan)
        self.assertEqual(len(specs), 1)
        self.assertEqual(specs[0]["visual_key"], "V1")
        self.assertEqual(specs[0]["value"], 0.8)

    def test_registered_tableau_bitmap_becomes_powerbi_image_visual(self):
        doc = registered_image_visual_json(
            {"asset_path": "Image/tab_home.png"},
            {"x": 0, "y": 0, "z": 1, "height": 600, "width": 800, "tabOrder": 1},
            "visual-schema",
            {
                "Image/tab_home.png": {
                    "display_name": "tab_home.png",
                    "item_name": "tab_home.png",
                }
            },
        )
        self.assertEqual(doc["visual"]["visualType"], "image")
        resource = doc["visual"]["objects"]["image"][0]["properties"]["sourceFile"]["image"]["url"]["expr"]["ResourcePackageItem"]
        self.assertEqual(resource["PackageName"], "RegisteredResources")
        self.assertEqual(resource["ItemName"], "tab_home.png")

    def test_validator_detects_missing_source_dashboard_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "planning").mkdir(parents=True)
            (root / "powerbi_artifact").mkdir(parents=True)
            (root / "planning" / "model_plan.json").write_text(
                json.dumps({"workbooks": [{"tables": []}]}), encoding="utf-8"
            )
            (root / "planning" / "visual_plan.json").write_text(
                json.dumps(
                    {
                        "workbooks": [
                            {
                                "visuals": [],
                                "dashboards": [
                                    {"source_dashboard_name": "Home"},
                                    {"source_dashboard_name": "Executive Summary"},
                                ],
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            (root / "powerbi_artifact" / "artifact_manifest.json").write_text(
                json.dumps(
                    {
                        "summary": {
                            "worksheet_visuals_generated": 0,
                            "worksheet_visuals_suppressed": 0,
                            "parameter_controls_generated": 0,
                        }
                    }
                ),
                encoding="utf-8",
            )
            issues = []
            validate_plan_coverage(
                root,
                {
                    "visuals": [],
                    "pages": [{"display_name": "Executive Summary"}],
                },
                {"tables": {}},
                issues,
            )
            self.assertTrue(any(x.get("code") == "DASHBOARD_PAGE_MISSING" for x in issues))


if __name__ == "__main__":
    unittest.main()
