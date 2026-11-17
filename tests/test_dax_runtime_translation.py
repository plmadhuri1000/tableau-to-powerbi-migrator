from __future__ import annotations

import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = PROJECT_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from best_effort_artifact_builder import (
    translate_dependency_display,
    translate_parameter_measure_predicate,
    translate_simple_concat,
    translate_simple_field_display,
)
from dax_review_resolver import add_contextual_rank_candidates, safe_validated_candidate
from runtime_safe_artifact_builder import (
    displayed_calculation_ids,
    filter_calculation_ids,
    rewrite_measure_aggregations,
)


class DaxRuntimeTranslationTests(unittest.TestCase):
    def test_simple_field_display_translation(self) -> None:
        fields = {
            "sales": "'Orders'[Sales]",
            "discount": "'Orders'[Discount]",
        }

        sales = translate_simple_field_display(
            '"$ " + STR(ROUND(SUM([Sales])/1000 ,2)) + " k"',
            fields,
        )
        discount = translate_simple_field_display(
            'STR(ROUND(AVG([Discount])*100 , 1)) + " %"',
            fields,
        )

        self.assertEqual(
            sales,
            '"$ " & FORMAT(ROUND(DIVIDE(SUM(\'Orders\'[Sales]), 1000), 2), "0.00") & " k"',
        )
        self.assertEqual(
            discount,
            'FORMAT(ROUND(AVERAGE(\'Orders\'[Discount]) * 100, 1), "0.0") & " %"',
        )

    def test_measure_concat_keeps_resolved_measure_references(self) -> None:
        lookup = {
            "prefix source": "[kpi prefix]",
            "value source": "[kpi calculation]",
            "suffix source": "[kpi suffix]",
        }
        formula = (
            "[prefix source] + STR([value source]) + [suffix source]"
        )

        self.assertEqual(
            translate_simple_concat(formula, lookup),
            '[kpi prefix] & FORMAT([kpi calculation], "General Number") & [kpi suffix]',
        )

    def test_dependency_display_translation_does_not_require_ai_candidate(self) -> None:
        lookup = {
            "sales cy source": "[Sales CY]",
            "discount cy source": "[Discount CY]",
        }

        currency = translate_dependency_display(
            '"$ " + STR(ROUND(SUM([Sales CY Source] / 1000),2)) + " k"',
            lookup,
        )
        percent = translate_dependency_display(
            'STR(ROUND(AVG([Discount CY Source])*100 , 1)) + " %"',
            lookup,
        )

        self.assertEqual(
            currency,
            '"$ " & FORMAT(ROUND(DIVIDE([Sales CY], 1000), 2), "0.00") & " k"',
        )
        self.assertEqual(
            percent,
            'FORMAT(ROUND([Discount CY] * 100, 1), "0.0") & " %"',
        )

    def test_parameter_rank_predicate_translation_does_not_require_ai_candidate(self) -> None:
        expression = translate_parameter_measure_predicate(
            "[Bottom Rank] <= [Parameters].[Top N] OR [Top Rank] <= [Parameters].[Top N]",
            {
                "bottom rank": "[bottom_rank]",
                "top rank": "[top_rank]",
            },
            {
                "top n": "SELECTEDVALUE('Parameter_top_n'[Value], 5)",
            },
        )

        self.assertEqual(
            expression,
            "[bottom_rank] <= SELECTEDVALUE('Parameter_top_n'[Value], 5) || "
            "[top_rank] <= SELECTEDVALUE('Parameter_top_n'[Value], 5)",
        )

    def test_sum_count_over_measure_is_rewritten_before_generation(self) -> None:
        rewritten, notes = rewrite_measure_aggregations(
            "SUM([Discount CY]) / COUNT([Discount CY])",
            {"discount cy"},
        )

        self.assertEqual(rewritten, "[Discount CY]")
        self.assertIn(
            "SUM_COUNT_MEASURE_AVERAGE_REWRITTEN:Discount CY",
            notes,
        )

    def test_single_axis_rank_gets_contextual_rankx_candidate(self) -> None:
        dax_plan = {
            "workbooks": [
                {
                    "workbook_name": "Sample",
                    "calculations": [
                        {
                            "source_calculation_id": "[RankCalc]",
                            "source_calculation_name": "Rank",
                            "source_formula": "RANK([MetricCalc],'desc')",
                            "translation_status": "REVIEW_REQUIRED",
                            "candidate_dax_expression": None,
                            "dependencies": [
                                {
                                    "source_calculation_id": "[MetricCalc]",
                                    "target_reference": "[Metric]",
                                }
                            ],
                        }
                    ],
                }
            ]
        }
        visual_plan = {
            "workbooks": [
                {
                    "workbook_name": "Sample",
                    "visuals": [
                        {
                            "source_worksheet_name": "Ranking Sheet",
                            "source_visual_evidence": {
                                "row_axis": {
                                    "binding_kind": "FIELD",
                                    "binding_status": "PLANNED",
                                    "source_role": "dimension",
                                    "target_reference": "'Orders'[Sub-Category]",
                                },
                                "column_axis": {
                                    "binding_kind": "TABLEAU_SPECIAL_FIELD",
                                    "binding_status": "REVIEW_REQUIRED",
                                },
                            },
                            "target_context": {
                                "calculations": [
                                    {"source_calculation_id": "[RankCalc]"}
                                ]
                            },
                        }
                    ],
                }
            ]
        }

        added = add_contextual_rank_candidates(dax_plan, visual_plan)
        calculation = dax_plan["workbooks"][0]["calculations"][0]

        self.assertEqual(len(added), 1)
        self.assertEqual(
            calculation["candidate_dax_expression"],
            "RANKX(ALLSELECTED('Orders'[Sub-Category]), [Metric], , DESC, Skip)",
        )
        self.assertEqual(calculation["translation_status"], "REVIEW_REQUIRED")
        self.assertEqual(calculation["validation_status"], "PASS")

    def test_validated_non_context_candidate_can_be_promoted(self) -> None:
        calculation = {
            "translation_status": "REVIEW_REQUIRED",
            "candidate_dax_expression": "SUM('Orders'[Sales])",
            "validation_status": "PASS",
            "validation_issues": [],
            "semantic_review_reasons": [],
            "dependencies": [],
            "referenced_parameters": [],
            "source_formula": "SUM([Sales])",
        }

        safe, blockers, method = safe_validated_candidate(calculation, set())

        self.assertTrue(safe)
        self.assertEqual(blockers, [])
        self.assertEqual(method, "DETERMINISTIC_VALIDATED_CANDIDATE")

    def test_filter_only_calculations_are_detected_from_evidence(self) -> None:
        visual = {
            "source_visual_evidence": {
                "rows": "[ds].[none:Category:nk]",
                "columns": "[ds].[:Measure Names]",
                "mark_encodings": [
                    {
                        "channel": "SIZE",
                        "source_column": "[ds].[usr:DisplayCalc:qk]",
                    }
                ],
                "filters": [
                    {
                        "binding": {
                            "binding_kind": "CALCULATION",
                            "source_field_id": "[FilterCalc]",
                        }
                    }
                ],
            }
        }

        filter_ids = filter_calculation_ids(visual)
        display_ids = displayed_calculation_ids(visual)

        self.assertEqual(filter_ids, {"[filtercalc]"})
        self.assertIn("[displaycalc]", display_ids)
        self.assertNotIn("[filtercalc]", display_ids)


if __name__ == "__main__":
    unittest.main()
