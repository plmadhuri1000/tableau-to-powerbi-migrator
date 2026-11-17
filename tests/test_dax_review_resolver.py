from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = PROJECT_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

import dax_review_resolver


class DaxReviewResolverTests(unittest.TestCase):
    def test_conditional_aggregate_rejects_cross_table_predicate(self) -> None:
        candidate = "SUM(IF('Calendar'[Year] = 2025, 'Orders'[Sales], BLANK()))"
        self.assertIsNone(dax_review_resolver.rewrite_conditional_aggregate_candidate(candidate))

    def test_conditional_aggregate_accepts_same_table_predicate(self) -> None:
        candidate = "SUM(IF('Orders'[Year] = 2025, 'Orders'[Sales], BLANK()))"
        self.assertEqual(
            dax_review_resolver.rewrite_conditional_aggregate_candidate(candidate),
            "SUMX(FILTER('Orders', 'Orders'[Year] = 2025), 'Orders'[Sales])",
        )

    def test_proven_contextual_table_calc_can_be_promoted(self) -> None:
        calculation = {
            "translation_status": "REVIEW_REQUIRED",
            "candidate_dax_expression": "VAR X = 1 RETURN X",
            "validation_status": "PASS",
            "validation_issues": [],
            "dependencies": [],
            "source_formula": "WINDOW_AVG(SUM([Sales]), -2, 0)",
            "semantic_review_reasons": [
                "UPSTREAM_MODEL_PLAN_REVIEW_REQUIRED",
                "TARGET_OBJECT_TYPE_REVIEW_REQUIRED",
                "TABLEAU_TABLE_CALCULATION_CONTEXT",
            ],
            "contextual_candidate": {
                "method": "TABLEAU_WINDOW_AVG_PERIOD_REVIEW_DAX",
                "semantic_equivalence_proven": True,
                "proof": ["SINGLE_PROVEN_TIME_ADDRESSING_AXIS"],
            },
        }

        safe, blockers, method = dax_review_resolver.safe_validated_candidate(
            calculation, set()
        )

        self.assertTrue(safe)
        self.assertEqual(blockers, [])
        self.assertEqual(method, "DETERMINISTIC_PROVEN_TABLEAU_TABLE_CALC")

    def test_pareto_tie_proof_reads_materialized_source(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            tables = root / "materialized_source" / "tables"
            tables.mkdir(parents=True)
            csv_path = tables / "data.csv"
            csv_path.write_text(
                "Sub-Category,Sales\nPhones,100\nPhones,50\nChairs,80\nStorage,25\n",
                encoding="utf-8",
            )

            self.assertTrue(
                dax_review_resolver._aggregate_measure_values_are_unique(
                    root, "Sub-Category", "Sales"
                )
            )

            csv_path.write_text(
                "Sub-Category,Sales\nPhones,100\nChairs,100\n",
                encoding="utf-8",
            )
            self.assertFalse(
                dax_review_resolver._aggregate_measure_values_are_unique(
                    root, "Sub-Category", "Sales"
                )
            )

    def test_refresh_dax_summaries_recalculates_status_counts(self) -> None:
        dax_plan = {
            "summary": {
                "generated_count": 3,
                "review_required_count": 25,
                "custom_field": "preserved",
            },
            "workbooks": [
                {
                    "workbook_name": "Sample",
                    "summary": {
                        "generated_count": 3,
                        "review_required_count": 25,
                        "workbook_custom_field": "preserved",
                    },
                    "calculations": [
                        {
                            "translation_status": "GENERATED",
                            "candidate_dax_expression": "[A]",
                            "validation_status": "PASS",
                        },
                        {
                            "translation_status": "GENERATED",
                            "validation_status": "PASS",
                        },
                        {
                            "translation_status": "REVIEW_REQUIRED",
                            "rejected_candidate_dax_expression": "[Bad]",
                            "validation_status": "FAIL",
                        },
                    ],
                }
            ],
        }

        dax_review_resolver.refresh_dax_summaries(dax_plan)

        workbook_summary = dax_plan["workbooks"][0]["summary"]
        self.assertEqual(workbook_summary["calculation_count"], 3)
        self.assertEqual(workbook_summary["generated_count"], 2)
        self.assertEqual(workbook_summary["review_required_count"], 1)
        self.assertEqual(workbook_summary["unsupported_count"], 0)
        self.assertEqual(workbook_summary["candidate_expression_count"], 1)
        self.assertEqual(workbook_summary["rejected_candidate_count"], 1)
        self.assertEqual(workbook_summary["validation_failure_count"], 1)
        self.assertEqual(
            workbook_summary["workbook_custom_field"], "preserved"
        )

        top_summary = dax_plan["summary"]
        self.assertEqual(top_summary["calculation_count"], 3)
        self.assertEqual(top_summary["generated_count"], 2)
        self.assertEqual(top_summary["review_required_count"], 1)
        self.assertFalse(top_summary["ready_for_automatic_materialization"])
        self.assertEqual(top_summary["custom_field"], "preserved")

    def test_promote_safe_dax_persists_refreshed_summaries(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            generation = root / "generation"
            planning = root / "planning"
            generation.mkdir()
            planning.mkdir()

            dax_plan = {
                "summary": {
                    "calculation_count": 2,
                    "generated_count": 0,
                    "review_required_count": 2,
                    "unsupported_count": 0,
                    "rejected_candidate_count": 0,
                    "validation_failure_count": 0,
                    "ready_for_automatic_materialization": False,
                },
                "workbooks": [
                    {
                        "workbook_name": "Sample",
                        "summary": {
                            "calculation_count": 2,
                            "generated_count": 0,
                            "review_required_count": 2,
                            "unsupported_count": 0,
                            "candidate_expression_count": 1,
                            "rejected_candidate_count": 0,
                            "validation_failure_count": 0,
                        },
                        "calculations": [
                            {
                                "source_calculation_id": "calc-safe",
                                "source_calculation_name": "Safe Parameter Calc",
                                "target_name": "Safe Parameter Calc",
                                "translation_status": "REVIEW_REQUIRED",
                                "candidate_dax_expression": "SELECTEDVALUE('Parameter'[Value])",
                                "validation_status": "PASS",
                                "validation_issues": [],
                                "semantic_review_reasons": [
                                    "PARAMETER_DEPENDENT_IMPLEMENTATION"
                                ],
                                "dependencies": [],
                                "referenced_parameters": [
                                    {
                                        "source_parameter_name": "P",
                                        "target_binding_status": "PLANNED",
                                        "selected_value_expression": "SELECTEDVALUE('Parameter'[Value])",
                                    }
                                ],
                                "source_formula": "CASE [Parameters].[P] WHEN 'A' THEN 1 ELSE 0 END",
                            },
                            {
                                "source_calculation_id": "calc-review",
                                "source_calculation_name": "Needs Review",
                                "translation_status": "REVIEW_REQUIRED",
                                "candidate_dax_expression": None,
                                "validation_status": "PASS",
                                "validation_issues": [],
                                "semantic_review_reasons": [],
                                "dependencies": [],
                                "referenced_parameters": [],
                                "source_formula": "RANK(SUM([Sales]))",
                            },
                        ],
                    }
                ],
            }

            (generation / "dax_plan.json").write_text(
                json.dumps(dax_plan), encoding="utf-8"
            )
            (planning / "visual_plan.json").write_text(
                json.dumps({"workbooks": []}), encoding="utf-8"
            )
            (planning / "model_plan.json").write_text(
                json.dumps(
                    {
                        "workbooks": [
                            {
                                "workbook_name": "Sample",
                                "field_mappings": [],
                                "parameter_mappings": [],
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )

            report = dax_review_resolver.promote_safe_dax(root)

            persisted = json.loads(
                (generation / "dax_plan.json").read_text(encoding="utf-8")
            )

            self.assertEqual(report["promoted_dax_count"], 1)
            self.assertEqual(persisted["summary"]["generated_count"], 1)
            self.assertEqual(
                persisted["summary"]["review_required_count"], 1
            )
            self.assertEqual(
                persisted["workbooks"][0]["summary"]["generated_count"], 1
            )
            self.assertEqual(
                persisted["workbooks"][0]["summary"]["review_required_count"],
                1,
            )
            self.assertEqual(report["artifact_dax_available_count"], 1)
            self.assertEqual(report["artifact_dax_deferred_count"], 1)

    def test_validated_if_parameter_candidate_can_be_promoted(self) -> None:
        calculation = {
            "translation_status": "REVIEW_REQUIRED",
            "candidate_dax_expression": "IF(SELECTEDVALUE('Parameter_P'[Value]) = 2026, SUM('T'[x]), 0)",
            "validation_status": "PASS",
            "validation_issues": [],
            "dependencies": [],
            "source_formula": "IF [Parameters].[P] = 2026 THEN SUM([x]) ELSE 0 END",
            "semantic_review_reasons": [
                "PARAMETER_DEPENDENT_IMPLEMENTATION",
                "UPSTREAM_MODEL_PLAN_REVIEW_REQUIRED",
            ],
            "referenced_parameters": [
                {
                    "source_parameter_name": "P",
                    "target_binding_status": "PLANNED",
                    "selected_value_expression": "SELECTEDVALUE('Parameter_P'[Value])",
                }
            ],
        }

        safe, blockers, method = dax_review_resolver.safe_validated_candidate(
            calculation, set()
        )

        self.assertTrue(safe)
        self.assertEqual(blockers, [])
        self.assertEqual(method, "DETERMINISTIC_VALIDATED_PARAMETER_CANDIDATE")

    def test_validated_downstream_candidate_can_clear_model_plan_review_reason(self) -> None:
        calculation = {
            "translation_status": "REVIEW_REQUIRED",
            "candidate_dax_expression": "DIVIDE([A] - [B], [B])",
            "validation_status": "PASS",
            "validation_issues": [],
            "dependencies": [
                {"source_calculation_id": "[A]"},
                {"source_calculation_id": "[B]"},
            ],
            "source_formula": "([A]-[B])/[B]",
            "semantic_review_reasons": [
                "UPSTREAM_MODEL_PLAN_REVIEW_REQUIRED",
                "UPSTREAM_DEPENDENCY_REVIEW_REQUIRED",
            ],
            "referenced_parameters": [],
        }

        safe, blockers, method = dax_review_resolver.safe_validated_candidate(
            calculation, {"[A]", "[B]"}
        )

        self.assertTrue(safe)
        self.assertEqual(blockers, [])
        self.assertEqual(method, "DETERMINISTIC_VALIDATED_CANDIDATE")

    def test_conditional_aggregate_candidate_rewrites_to_iterator(self) -> None:
        expression = (
            "SUM(IF(YEAR('T'[d]) = SELECTEDVALUE('Parameter_P'[Value], 2024), "
            "'T'[x], BLANK()))"
        )

        rewritten = dax_review_resolver.rewrite_conditional_aggregate_candidate(
            expression
        )

        self.assertEqual(
            rewritten,
            "SUMX(FILTER('T', YEAR('T'[d]) = SELECTEDVALUE('Parameter_P'[Value], 2024)), 'T'[x])",
        )

    def test_conditional_aggregate_candidate_rewrites_two_argument_if(self) -> None:
        expression = (
            "SUM(IF(YEAR('T'[d]) = SELECTEDVALUE('Parameter_P'[Value], 2024), "
            "'T'[x]))"
        )

        rewritten = dax_review_resolver.rewrite_conditional_aggregate_candidate(
            expression
        )

        self.assertEqual(
            rewritten,
            "SUMX(FILTER('T', YEAR('T'[d]) = SELECTEDVALUE('Parameter_P'[Value], 2024)), 'T'[x])",
        )

    def test_normalizer_rewrites_already_generated_expression(self) -> None:
        plan = {
            "workbooks": [{
                "calculations": [{
                    "source_calculation_id": "[C]",
                    "source_calculation_name": "C",
                    "translation_status": "GENERATED",
                    "candidate_dax_expression": "SUM(IF('T'[flag] = 1, 'T'[x]))",
                    "dax_expression": "SUM(IF('T'[flag] = 1, 'T'[x]))",
                    "validation_status": "PASS",
                    "validation_issues": [],
                }]
            }]
        }

        rewrites = dax_review_resolver.normalize_conditional_aggregate_candidates(plan)
        calc = plan["workbooks"][0]["calculations"][0]
        expected = "SUMX(FILTER('T', 'T'[flag] = 1), 'T'[x])"
        self.assertEqual(calc["candidate_dax_expression"], expected)
        self.assertEqual(calc["dax_expression"], expected)
        self.assertEqual(len(rewrites), 2)

    def test_target_object_type_review_is_not_independent_blocker_for_safe_measure(self) -> None:
        calculation = {
            "translation_status": "REVIEW_REQUIRED",
            "candidate_dax_expression": "DIVIDE([A] - [B], [B])",
            "validation_status": "PASS",
            "validation_issues": [],
            "dependencies": [
                {"source_calculation_id": "[A]"},
                {"source_calculation_id": "[B]"},
            ],
            "source_formula": "([A]-[B])/[B]",
            "semantic_review_reasons": [
                "TARGET_OBJECT_TYPE_REVIEW_REQUIRED",
                "UPSTREAM_DEPENDENCY_REVIEW_REQUIRED",
            ],
            "referenced_parameters": [],
        }

        safe, blockers, method = dax_review_resolver.safe_validated_candidate(
            calculation, {"[A]", "[B]"}
        )

        self.assertTrue(safe)
        self.assertEqual(blockers, [])
        self.assertEqual(method, "DETERMINISTIC_VALIDATED_CANDIDATE")


if __name__ == "__main__":
    unittest.main()
