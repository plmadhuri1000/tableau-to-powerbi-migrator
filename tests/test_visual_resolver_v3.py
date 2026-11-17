from src.visual_review_resolver import (classify_existing_reason, workbook_for_name, binding_counts, role_counts, resolve_visual)

def test_hard_reason_not_softened_by_layout_word():
    assert classify_existing_reason('DASHBOARD_AXIS_CALCULATION_UNSUPPORTED') == 'HARD'

def test_empty_reason_is_not_safe():
    assert classify_existing_reason('') == 'UNKNOWN'

def test_wrong_named_workbook_not_borrowed():
    assert workbook_for_name({'workbooks':[{'workbook_name':'Other'}]}, 'Requested') is None

def test_malformed_context_never_counts_as_valid_binding():
    visual={'target_context':{'fields':[None, {'source_role':'dimension','source_datatype':'string'}], 'calculations':'broken'}}
    assert binding_counts(visual) == {'fields':1,'calculations':0,'parameters':0}
    assert role_counts(visual) == {'dimensions':1,'measures':0}

def test_scaffold_with_hard_reason_stays_review():
    visual={'source_worksheet_name':'Sample','target_visual_type':'TABLE','review_reasons':['UNRESOLVED_BINDING'], 'target_context':{'fields':[]}}
    r=resolve_visual(visual, {}, {}, full_page_coordinate_scaffold=True)
    assert r['resolution_status']=='REVIEW_REQUIRED'
