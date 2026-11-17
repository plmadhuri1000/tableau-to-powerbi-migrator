"""Unsupported visual types may show source-only review previews, never parity."""
from unittest.mock import patch
from src import powerbi_artifact_generator as generator


def source_visual(reason='TARGET_VISUAL_TYPE_NOT_MATERIALIZABLE'):
    return {
        'visual_key': 'wb::sheet',
        'status': 'REVIEW_REQUIRED',
        'target_visual_type': 'UNSUPPORTED_CUSTOM_MARK',
        'artifact_generation_status': 'SUPPRESSED_WITH_DEVELOPER_REVIEW',
        'artifact_suppression_reason': reason,
        'source_visual_evidence': {'rows': '[ds].[Category]'},
    }


def test_unsupported_type_with_explicit_projections_can_preview():
    with patch.object(generator, 'explicit_review_table_state', return_value={
        'Values': {'projections': [{'field': 'known'}]}
    }):
        assert generator.safe_review_preview(source_visual(), {})


def test_unsupported_type_without_explicit_projections_remains_suppressed():
    with patch.object(generator, 'explicit_review_table_state', return_value=None):
        assert not generator.safe_review_preview(source_visual(), {})


def test_missing_dax_evidence_never_uses_preview():
    with patch.object(generator, 'explicit_review_table_state', return_value={
        'Values': {'projections': [{'field': 'known'}]}
    }):
        assert not generator.safe_review_preview(source_visual('MISSING_WORKBOOK_DAX_PLAN'), {})


def test_unproven_table_calculation_stays_suppressed():
    visual = source_visual()
    visual['review_reasons'] = ['TABLEAU_INDEX_PARTITION_ADDRESS_SORT_NOT_PROVEN']
    with patch.object(generator, 'explicit_review_table_state', return_value={
        'Values': {'projections': [{'field': 'known'}]}
    }):
        assert not generator.safe_review_preview(visual, {})
