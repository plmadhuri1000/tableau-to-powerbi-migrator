"""Generic safety gates for review-only native preview materialization."""
from copy import deepcopy

from src.powerbi_artifact_generator import safe_review_preview, unresolved_preview_dependencies


SEMANTIC = {
    "tables": ["Orders"], "calc_map": {}, "aggregate_calc_map": {},
    "date_part_map": {}, "parameters": {},
}


def chart():
    return {
        "status": "REVIEW_REQUIRED", "target_visual_type": "LINE_CHART",
        "target_context": {"fields": [
            {"source_field_id": "[Date]", "target_table": "Orders", "target_column": "Date",
             "source_role": "dimension", "mapping_status": "PLANNED"},
            {"source_field_id": "[Sales]", "target_table": "Orders", "target_column": "Sales",
             "source_role": "measure", "mapping_status": "PLANNED"},
        ]},
        "source_visual_evidence": {
            "columns": "[ds].[wk:Date:qk]", "rows": "[ds].[sum:Sales:qk]",
        },
    }


def test_valid_authored_chart_still_previewable():
    assert safe_review_preview(chart(), SEMANTIC)


def test_unproven_calc_blocks_native_preview():
    visual = chart()
    visual["review_reasons"] = ["CALCULATION_SEMANTIC_REVIEW_REQUIRED"]
    assert unresolved_preview_dependencies(visual)
    assert not safe_review_preview(visual, SEMANTIC)


def test_missing_filters_block_native_preview():
    visual = chart()
    visual["review_reasons"] = ["FILTER_NOT_PLANNED"]
    assert not safe_review_preview(visual, SEMANTIC)


def test_missing_dax_plan_blocks_native_preview():
    visual = chart()
    visual["artifact_suppression_reason"] = "MISSING_WORKBOOK_DAX_PLAN"
    assert not safe_review_preview(visual, SEMANTIC)


def test_reason_string_not_interpreted_as_sequence_of_characters():
    visual = chart()
    visual["review_reasons"] = "FILTER_MEMBERS_MISSING"
    assert unresolved_preview_dependencies(visual)
