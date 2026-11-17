from __future__ import annotations

import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = PROJECT_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

import optimization_analyzer
import visual_review_resolver


class ReviewFalsePositiveResolutionTests(unittest.TestCase):
    def test_unused_context_calculation_does_not_block_visual(self) -> None:
        visual = {
            "source_visual_evidence": {
                "columns": "[ds].[:Measure Names]",
                "rows": None,
                "filters": [
                    {
                        "binding": {"special_field": "Measure Names"},
                        "member_bindings": [
                            {
                                "raw_expression": "[ds].[usr:calc-used:qk]",
                                "source_field_id": "[calc-used]",
                            }
                        ],
                    }
                ],
            },
            "target_context": {
                "calculations": [
                    {
                        "source_calculation_id": "[calc-used]",
                        "source_calculation_name": "Used",
                    },
                    {
                        "source_calculation_id": "[calc-unused]",
                        "source_calculation_name": "Unused",
                    },
                ]
            },
        }

        used, unused = visual["target_context"]["calculations"]
        self.assertTrue(
            visual_review_resolver.calculation_explicitly_referenced(
                visual, used
            )
        )
        self.assertFalse(
            visual_review_resolver.calculation_explicitly_referenced(
                visual, unused
            )
        )

    def test_string_and_date_fields_confirm_chart_dimensions(self) -> None:
        visual = {
            "target_context": {
                "fields": [
                    {"source_role": None, "source_datatype": "string"},
                    {"source_role": None, "source_datatype": "date"},
                    {"source_role": "measure", "source_datatype": "real"},
                ],
                "calculations": [],
            }
        }

        counts = visual_review_resolver.role_counts(visual)
        self.assertEqual(counts["dimensions"], 2)
        self.assertEqual(counts["measures"], 1)

    def test_optimizer_blocks_only_review_calculations_used_by_visuals(self) -> None:
        dax_workbook = {
            "calculations": [
                {
                    "source_calculation_id": "[calc-used]",
                    "source_calculation_name": "Used Review Calc",
                    "target_name": "Used Review Calc",
                    "translation_status": "REVIEW_REQUIRED",
                },
                {
                    "source_calculation_id": "[calc-unused]",
                    "source_calculation_name": "Unused Review Calc",
                    "target_name": "Unused Review Calc",
                    "translation_status": "REVIEW_REQUIRED",
                },
            ]
        }
        visual_workbook = {
            "visuals": [
                {
                    "source_visual_evidence": {
                        "rows": "[ds].[usr:calc-used:qk]"
                    }
                }
            ]
        }
        recommendations = []

        summary = optimization_analyzer.inspect_dax(
            dax_workbook, recommendations, visual_workbook
        )

        blocker = next(
            item
            for item in recommendations
            if item["code"] == "DAX_REVIEW_ITEMS_REMAIN"
        )
        self.assertEqual(blocker["affected_objects"], ["Used Review Calc"])
        self.assertEqual(summary["review_required_count"], 2)
        self.assertEqual(summary["used_review_required_count"], 1)
        self.assertEqual(summary["unused_review_required_count"], 1)

    def test_level_members_without_members_means_all_and_does_not_block(self) -> None:
        visual = {
            "source_visual_evidence": {
                "filters": [
                    {
                        "filter_key": "F001",
                        "filter_class": "categorical",
                        "target_strategy": "POWER_BI_BASIC_FILTER",
                        "migration_status": "PLANNED",
                        "group_functions": ["level-members"],
                        "members": [],
                        "binding": {
                            "binding_kind": "FIELD",
                            "binding_status": "PLANNED",
                            "target_table": "T",
                            "target_column": "Category",
                        },
                    }
                ]
            }
        }
        self.assertEqual(visual_review_resolver.check_filters(visual), [])

    def test_tableau_action_filter_does_not_become_static_filter_blocker(self) -> None:
        visual = {
            "source_visual_evidence": {
                "filters": [
                    {
                        "filter_key": "F002",
                        "filter_class": "categorical",
                        "migration_status": "REVIEW_REQUIRED",
                        "review_reason": "FILTER_BINDING_UNRESOLVED",
                        "action_filter": "[Action - Helper Sheet]",
                        "binding": {
                            "binding_kind": "UNRESOLVED",
                            "binding_status": "UNRESOLVED",
                        },
                    }
                ]
            }
        }
        self.assertEqual(visual_review_resolver.check_filters(visual), [])

    def test_window_max_padding_calculation_is_axis_scaffold_only(self) -> None:
        visual = {
            "source_visual_evidence": {
                "rows": "[ds].[none:Category:nk]",
                "columns": "[ds].[usr:calc-pad:qk]",
                "mark_encodings": [
                    {"channel": "SIZE", "source_column": "[ds].[sum:Sales:qk]"}
                ],
                "filters": [],
            }
        }
        calculation = {
            "source_calculation_id": "[calc-pad]",
            "source_formula": "WINDOW_MAX(SUM([Sales])) * 1.5",
        }
        self.assertTrue(
            visual_review_resolver.calculation_is_axis_scaffold(visual, calculation)
        )

    def test_optimizer_ignores_axis_padding_review_calculation(self) -> None:
        dax_workbook = {
            "calculations": [
                {
                    "source_calculation_id": "[calc-pad]",
                    "source_calculation_name": "Axis Pad",
                    "target_name": "Axis Pad",
                    "source_formula": "WINDOW_MAX(SUM([Sales]))*1.5",
                    "translation_status": "REVIEW_REQUIRED",
                },
                {
                    "source_calculation_id": "[calc-business]",
                    "source_calculation_name": "Business Review",
                    "target_name": "Business Review",
                    "source_formula": "{FIXED [Category]: SUM([Sales])}",
                    "translation_status": "REVIEW_REQUIRED",
                },
            ]
        }
        visual_workbook = {
            "visuals": [
                {
                    "source_visual_evidence": {
                        "columns": "[ds].[usr:calc-pad:qk]",
                        "rows": "[ds].[none:Category:nk]",
                        "mark_encodings": [
                            {
                                "channel": "SIZE",
                                "source_column": "[ds].[usr:calc-business:qk]",
                            }
                        ],
                        "filters": [],
                    }
                }
            ]
        }
        recommendations = []
        summary = optimization_analyzer.inspect_dax(
            dax_workbook, recommendations, visual_workbook
        )
        blocker = next(
            item for item in recommendations
            if item["code"] == "DAX_REVIEW_ITEMS_REMAIN"
        )
        self.assertEqual(blocker["affected_objects"], ["Business Review"])
        self.assertEqual(summary["used_review_required_count"], 1)
        self.assertEqual(summary["unused_review_required_count"], 1)

    def test_planned_parameter_binding_can_render_while_behavior_remains_review(self):
        visual = {
            "target_context": {
                "parameters": [
                    {
                        "source_parameter_id": "[Parameters].[P]",
                        "source_parameter_name": "P",
                        "target_binding_status": "PLANNED",
                    }
                ]
            }
        }
        parameter_lookup = {
            "[Parameters].[P]": {
                "source_parameter_id": "[Parameters].[P]",
                "source_parameter_name": "P",
                "target_binding_status": "PLANNED",
                "behavior_review_status": "REVIEW_REQUIRED",
            }
        }

        self.assertEqual(
            visual_review_resolver.check_parameter_bindings(
                visual, parameter_lookup
            ),
            [],
        )


if __name__ == "__main__":
    unittest.main()
