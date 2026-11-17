from src import powerbi_artifact_generator as gen
from test_authored_marks_diagnostic_recovery_v8 import MODEL, marks_view

def test_index_suppression_recovers_only_authored_physical_fields():
    visual = marks_view('TABLEAU_INDEX_PARTITION_ADDRESS_SORT_NOT_PROVEN')
    visual['review_reasons'] = ['TABLEAU_INDEX_PARTITION_ADDRESS_SORT_NOT_PROVEN']
    state = gen.safe_calculation_diagnostic_state(visual, MODEL)
    assert state is not None
    assert [p['queryRef'] for p in state['Values']['projections']] == ['Orders.Category', 'Sum(Orders.Sales)']
    assert gen.safe_review_preview(visual, MODEL)

def test_absent_workbook_dax_stays_suppressed():
    visual = marks_view('TABLEAU_INDEX_PARTITION_ADDRESS_SORT_NOT_PROVEN')
    visual['review_reasons'] = ['MISSING_WORKBOOK_DAX_PLAN']
    assert gen.safe_calculation_diagnostic_state(visual, MODEL) is None

def test_unsupported_calculated_mark_is_not_invented():
    visual = marks_view('TABLEAU_INDEX_PARTITION_ADDRESS_SORT_NOT_PROVEN')
    visual['source_visual_evidence']['mark_encodings'] = [
      {'channel':'TEXT','source_column':'[ds].[INDEX_FIELD]'}]
    visual['target_context']['fields'] = []
    assert gen.safe_calculation_diagnostic_state(visual, MODEL) is None
