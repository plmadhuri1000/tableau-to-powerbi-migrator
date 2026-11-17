"""Unresolved DAX must not eliminate physical worksheet evidence or imply parity."""
from src import powerbi_artifact_generator as gen

MODEL = {"tables": ["Orders"], "calc_map": {}, "aggregate_calc_map": {},
         "date_part_map": {}, "parameters": {}}

def visual(reason="CALCULATION_NOT_MATERIALIZABLE"):
    return {
        "visual_key": "workbook::sheet", "status": "REVIEW_REQUIRED",
        "artifact_generation_status": "SUPPRESSED_WITH_DEVELOPER_REVIEW",
        "artifact_suppression_reason": reason,
        "target_visual_type": "LINE_CHART",
        "source_visual_evidence": {"rows": "[ds].[Category]", "columns": "[ds].[MissingCalc]"},
        "target_context": {"fields": [
            {"source_field_id": "[Category]", "target_table": "Orders",
             "target_column": "Category", "source_role": "dimension", "mapping_status": "PLANNED"},
            {"source_calculation_id": "[MissingCalc]", "translation_status": "REVIEW_REQUIRED",
             "source_role": "measure"},
        ]},
    }

def test_calc_diagnostic_only_contains_physical_source_fields():
    v = visual()
    state = gen.safe_calculation_diagnostic_state(v, MODEL)
    assert state and len(state['Values']['projections']) == 1
    assert state['Values']['projections'][0]['queryRef'] == 'Orders.Category'
    assert gen.safe_review_preview(v, MODEL)

def test_never_recovers_index_partition_or_missing_dax():
    for reason in ('TABLEAU_INDEX_PARTITION_ADDRESS_SORT_NOT_PROVEN', 'MISSING_WORKBOOK_DAX_PLAN'):
        v = visual()
        v['review_reasons'] = [reason]
        assert gen.safe_calculation_diagnostic_state(v, MODEL) is None
        assert not gen.safe_review_preview(v, MODEL)

def test_requires_real_physical_projection():
    v = visual()
    v['target_context']['fields'][0]['mapping_status'] = 'REVIEW_REQUIRED'
    assert gen.safe_calculation_diagnostic_state(v, MODEL) is None
    assert not gen.safe_review_preview(v, MODEL)

def test_never_promotes_a_planned_visual_to_a_diagnostic():
    v = visual()
    v['status'] = 'PLANNED'
    assert gen.safe_calculation_diagnostic_state(v, MODEL) is None
