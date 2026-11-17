"""Authored Marks-only views can yield source-only previews, without fake DAX."""
from src import powerbi_artifact_generator as gen

MODEL = {"tables": ["Orders"], "calc_map": {}, "aggregate_calc_map": {},
         "date_part_map": {}, "parameters": {}}


def marks_view(reason="CALCULATION_NOT_MATERIALIZABLE"):
    return {
        "status": "REVIEW_REQUIRED", "target_visual_type": "PIE_CHART",
        "artifact_generation_status": "SUPPRESSED_WITH_DEVELOPER_REVIEW",
        "artifact_suppression_reason": reason,
        "source_visual_evidence": {"rows": "", "columns": "", "mark_encodings": [
            {"channel": "COLOR", "source_column": "[ds].[Category]"},
            {"channel": "SIZE", "source_column": "[ds].[Sales]"},
        ]},
        "target_context": {"fields": [
            {"source_field_id": "[Category]", "target_table": "Orders", "target_column": "Category",
             "source_role": "dimension", "mapping_status": "PLANNED"},
            {"source_field_id": "[Sales]", "target_table": "Orders", "target_column": "Sales",
             "source_role": "measure", "mapping_status": "PLANNED"},
        ]},
    }


def test_mark_only_fields_survive_preview():
    state = gen.safe_calculation_diagnostic_state(marks_view(), MODEL)
    assert state is not None
    refs = [x["queryRef"] for x in state["Values"]["projections"]]
    assert refs == ["Orders.Category", "Sum(Orders.Sales)"]


def test_no_dependency_invention():
    view = marks_view()
    view["target_context"]["fields"].append({
        "source_field_id": "[Other]", "target_table": "Orders", "target_column": "Other",
        "source_role": "measure", "mapping_status": "PLANNED"})
    state = gen.safe_calculation_diagnostic_state(view, MODEL)
    assert "Orders.Other" not in [x["queryRef"] for x in state["Values"]["projections"]]


def test_unresolved_mark_calculation_never_projected():
    view = marks_view()
    view["source_visual_evidence"]["mark_encodings"].append(
        {"channel": "ANGLE", "source_column": "[ds].[UnknownMeasure]"})
    view["target_context"]["calculations"] = [{"source_calculation_id": "[UnknownMeasure]",
        "translation_status": "REVIEW_REQUIRED", "target_name": "UnknownMeasure"}]
    state = gen.safe_calculation_diagnostic_state(view, MODEL)
    assert len(state["Values"]["projections"]) == 2


def test_explicit_review_table_supports_marks_only():
    state = gen.explicit_review_table_state(marks_view(), MODEL)
    assert state is not None
    assert len(state["Values"]["projections"]) == 2
