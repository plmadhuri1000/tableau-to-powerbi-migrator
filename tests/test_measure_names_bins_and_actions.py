import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from best_effort_artifact_builder import (
    _tableau_small_multiple_pie_fallback,
    prepare_best_effort_plans,
)
from canonical_model_builder import get_calculation_metadata
from data_model_agent import build_final_workbook_plan
from dax_agent import deterministic_special_candidate
from powerbi_artifact_generator import (
    calculated_column_lines,
    lacks_renderable_tableau_marks,
    query_state,
)
from visual_review_resolver import check_filters, is_tableau_action_filter


class HrVisualSemanticsTests(unittest.TestCase):
    def _semantic(self):
        return {
            "tables": {"HR data": {}},
            "parameters": {},
            "calc_map": {
                "[Calculation_15903350600945857]": {
                    "table": "HR data",
                    "name": "Attrition  Count",
                    "object_type": "CALCULATED_COLUMN",
                    "role": "measure",
                },
                "[Calculation_15903350619779270]": {
                    "table": "HR data",
                    "name": "Attrition Count",
                    "object_type": "CALCULATED_COLUMN",
                    "role": "measure",
                },
                "[Calculation_15903350602285250]": {
                    "table": "MigrationMeasures",
                    "name": "Attrition Rate",
                    "object_type": "MEASURE",
                    "role": "measure",
                },
                "[Calculation_15903350602793155]": {
                    "table": "MigrationMeasures",
                    "name": "Active Employees",
                    "object_type": "MEASURE",
                    "role": "measure",
                },
            },
        }

    def test_row_level_tableau_calculation_is_emitted_as_calculated_column(self):
        lines = calculated_column_lines(
            {
                "target_name": "Attrition Count",
                "dax_expression": "IF('HR data'[Attrition]=\"Yes\",1,0)",
                "datatype": "integer",
                "role": "measure",
            }
        )
        text = "\n".join(lines)
        self.assertIn("column 'Attrition Count' =", text)
        self.assertNotIn("measure 'Attrition Count'", text)
        self.assertIn("summarizeBy: sum", text)


    def test_tableau_bin_metadata_is_preserved(self):
        metadata = get_calculation_metadata(
            {
                "calculation": {
                    "attributes": {
                        "class": "bin",
                        "formula": "[Age]",
                        "size": "3",
                        "peg": "0",
                        "decimals": "0",
                    }
                }
            }
        )
        self.assertEqual(metadata["calculation_class"], "bin")
        self.assertEqual(metadata["bin_size"], "3")
        self.assertEqual(metadata["bin_peg"], "0")

    def test_tableau_bin_overrides_conservative_ai_to_calculated_column(self):
        workbook_input = {
            "workbook_name": "Sample Workbook",
            "tables": [],
            "field_mappings": [],
            "relationships": [],
            "parameters": [],
            "calculations": [
                {
                    "agent_key": "C001",
                    "id": "[Age (bin)]",
                    "name": "Age (bin)",
                    "source_data_source_id": "ds",
                    "calculation_class": "bin",
                    "bin_size": "3",
                    "bin_peg": "0",
                    "bin_decimals": "0",
                    "dependencies": [],
                    "referenced_fields": [],
                    "referenced_parameters": [],
                    "referenced_source_tables": [
                        {
                            "target_table": "HR data",
                            "table_mapping_status": "PLANNED",
                        }
                    ],
                }
            ],
        }
        strategy = {"parameter_decisions": []}
        decisions = [
            {
                "calculation_key": "C001",
                "target_object_type": "REVIEW_REQUIRED",
                "status": "REVIEW_REQUIRED",
                "rationale": "Formula alone does not expose bin semantics.",
            }
        ]
        result = build_final_workbook_plan(workbook_input, strategy, decisions)
        mapping = result["calculation_mappings"][0]
        self.assertEqual(mapping["target_object_type"], "CALCULATED_COLUMN")
        self.assertEqual(mapping["target_table"], "HR data")
        self.assertEqual(mapping["status"], "PLANNED")
        self.assertEqual(mapping["bin_size"], "3")

    def test_tableau_bin_gets_deterministic_calculated_column_expression(self):
        expression = deterministic_special_candidate(
            {
                "calculation_class": "bin",
                "bin_size": "3",
                "bin_peg": "0",
                "referenced_fields": [
                    {"target_reference": "'HR data'[Age]"}
                ],
            }
        )
        self.assertEqual(
            expression,
            "INT(DIVIDE('HR data'[Age] - 0, 3)) * 3 + 0",
        )


    def test_unmaterializable_review_visual_is_marked_as_intentional_suppression(self):
        import json
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "planning").mkdir(parents=True)
            (root / "generation").mkdir(parents=True)

            (root / "planning" / "model_plan.json").write_text(
                json.dumps(
                    {
                        "workbooks": [
                            {
                                "workbook_name": "Sample Workbook",
                                "field_mappings": [],
                                "parameter_mappings": [],
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            (root / "generation" / "dax_plan.json").write_text(
                json.dumps(
                    {
                        "workbooks": [
                            {
                                "workbook_name": "Sample Workbook",
                                "calculations": [],
                                "parameters": [],
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            (root / "planning" / "visual_plan.json").write_text(
                json.dumps(
                    {
                        "workbooks": [
                            {
                                "workbook_name": "Sample Workbook",
                                "visuals": [
                                    {
                                        "visual_key": "V006",
                                        "source_worksheet_name": "KPI",
                                        "status": "REVIEW_REQUIRED",
                                        "target_visual_type": None,
                                    }
                                ],
                                "dashboards": [],
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )

            _, temp_visual, report = prepare_best_effort_plans(root)
            visual = temp_visual["workbooks"][0]["visuals"][0]

            self.assertEqual(
                visual["artifact_generation_status"],
                "SUPPRESSED_WITH_DEVELOPER_REVIEW",
            )
            self.assertEqual(
                visual["artifact_suppression_reason"],
                "TARGET_VISUAL_TYPE_NOT_MATERIALIZABLE",
            )
            self.assertTrue(visual["developer_review_required"])
            self.assertEqual(
                report["visuals"][0]["artifact_status"],
                "DEFERRED_TO_DEVELOPER",
            )

    def test_unencoded_helper_worksheet_is_review_gated(self):
        self.assertTrue(
            lacks_renderable_tableau_marks(
                {
                    "source_worksheet_name": "KPI",
                    "source_visual_evidence": {
                        "rows": None,
                        "columns": None,
                        "row_axis": None,
                        "column_axis": None,
                        "mark_encodings": [],
                    },
                    "target_context": {
                        "fields": [
                            {
                                "source_field_id": "[Education]",
                                "target_table": "HR data",
                                "target_column": "Education",
                            }
                        ]
                    },
                }
            )
        )

    def test_encoded_kpi_measure_names_sheet_is_not_suppressed(self):
        self.assertFalse(
            lacks_renderable_tableau_marks(
                {
                    "source_worksheet_name": "kpi",
                    "source_visual_evidence": {
                        "rows": None,
                        "columns": "[ds].[:Measure Names]",
                        "mark_encodings": [
                            {
                                "channel": "TEXT",
                                "source_column": "[ds].[Multiple Values]",
                            }
                        ],
                    },
                }
            )
        )

    def test_marks_card_pie_uses_color_as_category_and_text_measure_as_value(self):
        visual = {
            "source_visual_evidence": {
                "rows": None,
                "columns": None,
                "mark_encodings": [
                    {
                        "channel": "COLOR",
                        "source_column": "[ds].[none:Department:nk]",
                    },
                    {
                        "channel": "TEXT",
                        "source_column": "[ds].[sum:Calculation_15903350600945857:qk]",
                    },
                ],
                "filters": [],
            },
            "target_context": {
                "fields": [
                    {
                        "source_field_id": "[Department]",
                        "mapping_status": "PLANNED",
                        "target_table": "HR data",
                        "target_column": "Department",
                        "source_role": "dimension",
                        "source_datatype": "string",
                    }
                ],
                "calculations": [
                    {
                        "source_calculation_id": "[Calculation_15903350600945857]",
                        "translation_status": "GENERATED",
                        "target_name": "Attrition  Count",
                        "source_role": "measure",
                        "source_datatype": "integer",
                    }
                ],
            },
        }
        state = query_state(visual, "pieChart", self._semantic())
        self.assertEqual(
            state["Category"]["projections"][0]["queryRef"],
            "HR data.Department",
        )
        self.assertEqual(
            state["Y"]["projections"][0]["queryRef"],
            "Sum(HR data.Attrition  Count)",
        )

    def test_measure_names_members_become_multi_row_card_values(self):
        visual = {
            "source_visual_evidence": {
                "measure_names_member_bindings": [
                    {
                        "binding_kind": "FIELD",
                        "binding_status": "PLANNED",
                        "source_field_id": "[Employee Count]",
                        "target_table": "HR data",
                        "target_column": "Employee Count",
                        "source_role": "measure",
                        "source_datatype": "integer",
                        "raw_expression": "[ds].[sum:Employee Count:qk]",
                    },
                    {
                        "binding_kind": "CALCULATION",
                        "binding_status": "PLANNED",
                        "source_calculation_id": "[Calculation_15903350619779270]",
                        "source_role": "measure",
                        "source_datatype": "integer",
                        "raw_expression": "[ds].[sum:Calculation_15903350619779270:qk]",
                    },
                    {
                        "binding_kind": "CALCULATION",
                        "binding_status": "PLANNED",
                        "source_calculation_id": "[Calculation_15903350602285250]",
                        "source_role": "measure",
                        "source_datatype": "real",
                        "raw_expression": "[ds].[usr:Calculation_15903350602285250:qk]",
                    },
                    {
                        "binding_kind": "CALCULATION",
                        "binding_status": "PLANNED",
                        "source_calculation_id": "[Calculation_15903350602793155]",
                        "source_role": "measure",
                        "source_datatype": "integer",
                        "raw_expression": "[ds].[usr:Calculation_15903350602793155:qk]",
                    },
                    {
                        "binding_kind": "FIELD",
                        "binding_status": "PLANNED",
                        "source_field_id": "[Age]",
                        "target_table": "HR data",
                        "target_column": "Age",
                        "source_role": "measure",
                        "source_datatype": "integer",
                        "raw_expression": "[ds].[avg:Age:qk]",
                    },
                ]
            },
            "target_context": {"fields": [], "calculations": []},
        }
        state = query_state(visual, "multiRowCard", self._semantic())
        refs = [p["queryRef"] for p in state["Values"]["projections"]]
        self.assertEqual(
            refs,
            [
                "Sum(HR data.Employee Count)",
                "Sum(HR data.Attrition Count)",
                "MigrationMeasures.Attrition Rate",
                "MigrationMeasures.Active Employees",
                "Average(HR data.Age)",
            ],
        )

    def test_tableau_dashboard_action_filter_is_not_treated_as_static_filter(self):
        source_filter = {
            "filter_key": "F001",
            "source_column": "[ds].[Action (Department)]",
            "binding": {"field_name": "Action (Department)"},
            "migration_status": "REVIEW_REQUIRED",
        }
        self.assertTrue(is_tableau_action_filter(source_filter))
        visual = {"source_visual_evidence": {"filters": [source_filter]}}
        self.assertEqual(check_filters(visual), [])

    def test_multi_pane_pie_uses_review_safe_chart_fallback(self):
        visual = {
            "target_visual_type": "PIE_CHART",
            "source_visual_evidence": {
                "mark_classes": ["Pie", "Pie", "Pie"],
                "row_axis": None,
                "column_axis": {
                    "binding_status": "PLANNED",
                    "source_role": "dimension",
                },
                "mark_encodings": [
                    {"channel": "COLOR", "source_column": "[ds].[none:Gender:nk]"}
                ],
            },
            "target_context": {
                "fields": [
                    {"source_field_id": "[Gender]", "source_role": "dimension"}
                ]
            },
        }
        self.assertTrue(_tableau_small_multiple_pie_fallback(visual))


if __name__ == "__main__":
    unittest.main()


def _test_measure_names_filter_is_visual_semantics_not_static_filter(self):
    source_filter = {
        "filter_key": "F001",
        "filter_class": "categorical",
        "migration_status": "REVIEW_REQUIRED",
        "binding": {"special_field": "Measure Names", "binding_kind": "SPECIAL"},
    }
    visual = {"source_visual_evidence": {"filters": [source_filter]}}
    self.assertEqual(check_filters(visual), [])


HrVisualSemanticsTests.test_measure_names_filter_is_visual_semantics_not_static_filter = _test_measure_names_filter_is_visual_semantics_not_static_filter

class VisualAgentEnumHardeningTests(unittest.TestCase):
    def test_target_visual_type_unsupported_sentinel_is_normalized(self):
        from visual_agent import parse_visual_batch_response
        import json

        batch = [
            {
                "visual_key": "V001",
                "source_worksheet_name": "Example",
            }
        ]
        response = json.dumps(
            {
                "visual_decisions": [
                    {
                        "visual_key": "V001",
                        "status": "REVIEW_REQUIRED",
                        "target_visual_type": "UNSUPPORTED",
                        "title": "Example",
                        "rationale": "No meaningful mapping could be planned.",
                        "review_notes": [],
                    }
                ]
            }
        )

        decisions = parse_visual_batch_response(response, batch)
        self.assertEqual(decisions[0]["status"], "UNSUPPORTED")
        self.assertIsNone(decisions[0]["target_visual_type"])
