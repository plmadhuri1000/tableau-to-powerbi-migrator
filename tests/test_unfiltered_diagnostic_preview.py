from unittest.mock import patch
from src import powerbi_artifact_generator as gen


def visual(reasons):
    return {'visual_key':'V_demo','status':'REVIEW_REQUIRED','target_visual_type':'LINE_CHART',
            'source_visual_evidence':{'rows':'[ds].[Category]'},'review_reasons':reasons}


def test_filter_members_can_create_explicit_unfiltered_preview():
    with patch.object(gen,'explicit_review_table_state',return_value={'Values':{'projections':[{'queryRef':'T.C'}]}}):
        assert gen.safe_unfiltered_diagnostic_preview(visual(['TABLEAU_SPECIAL_FILTER_MEMBER_REVIEW_REQUIRED']), {})
        assert gen.safe_review_preview(visual(['TABLEAU_SPECIAL_FILTER_MEMBER_REVIEW_REQUIRED']), {})


def test_missing_evidence_never_creates_unfiltered_preview():
    with patch.object(gen,'explicit_review_table_state',return_value=None):
        assert not gen.safe_unfiltered_diagnostic_preview(visual(['FILTER_MEMBERS_MISSING']), {})


def test_unproven_calculations_block_filter_preview():
    with patch.object(gen,'explicit_review_table_state',return_value={'Values':{'projections':[{'queryRef':'T.C'}]}}):
        assert not gen.safe_unfiltered_diagnostic_preview(visual(['FILTER_MEMBERS_MISSING','CALCULATION_NOT_MATERIALIZABLE']), {})


def test_ranking_never_dropped_for_diagnostic_preview():
    with patch.object(gen,'explicit_review_table_state',return_value={'Values':{'projections':[{'queryRef':'T.C'}]}}):
        assert not gen.safe_unfiltered_diagnostic_preview(visual(['FILTER_MEMBERS_MISSING','TABLEAU_INDEX_PARTITION_ADDRESS_SORT_NOT_PROVEN']), {})


def test_unplanned_filter_can_create_labelled_unfiltered_diagnostic():
    with patch.object(gen,'explicit_review_table_state',return_value={'Values':{'projections':[{'queryRef':'T.C'}]}}):
        v = visual(['FILTER_NOT_PLANNED:F001'])
        assert gen.safe_unfiltered_diagnostic_preview(v, {})
        assert gen.safe_review_preview(v, {})
        # This stays review-required; it must never become a migrated chart.
        assert v['status'] == 'REVIEW_REQUIRED'


def test_unplanned_filter_cannot_hide_unknown_calculation():
    with patch.object(gen,'explicit_review_table_state',return_value={'Values':{'projections':[{'queryRef':'T.C'}]}}):
        assert not gen.safe_unfiltered_diagnostic_preview(
            visual(['FILTER_NOT_PLANNED:F001', 'CALCULATION_SEMANTIC_REVIEW_REQUIRED:X']), {})


def test_unplanned_filter_without_authored_fields_stays_suppressed():
    with patch.object(gen,'explicit_review_table_state',return_value=None):
        assert not gen.safe_unfiltered_diagnostic_preview(visual(['FILTER_NOT_PLANNED:F001']), {})
