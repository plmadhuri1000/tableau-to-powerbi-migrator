from src.visual_review_resolver import (
    classify_existing_reason, check_field_bindings,
    check_calculation_bindings, check_existing_review_reasons,
)

def test_unrecognized_ai_reason_never_silently_cleared():
    assert classify_existing_reason('AI_UNKNOWN_SEMANTIC_RISK') == 'UNKNOWN'
    assert check_existing_review_reasons({'review_reasons':['AI_UNKNOWN_SEMANTIC_RISK']})

def test_explicit_known_ai_review_remains_soft():
    assert classify_existing_reason('AI_REVIEW_REQUIRED') == 'SOFT'

def test_malformed_field_binding_blocks_instead_of_crashing():
    assert 'INVALID_FIELD_BINDING_RECORD' in check_field_bindings({'target_context': {'fields': [None]}})
    assert 'INVALID_FIELD_BINDING_COLLECTION' in check_field_bindings({'target_context': {'fields': 'invalid'}})

def test_malformed_calculation_binding_blocks_instead_of_crashing():
    assert 'INVALID_CALCULATION_BINDING_RECORD' in check_calculation_bindings({'target_context': {'calculations': [None]}}, {})
    assert 'INVALID_CALCULATION_BINDING_COLLECTION' in check_calculation_bindings({'target_context': {'calculations': 'invalid'}}, {})
