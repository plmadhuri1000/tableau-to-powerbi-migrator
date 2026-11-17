"""Runtime-safe field removal must not disguise migration fidelity loss."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from src.runtime_safe_artifact_builder import sanitize_visual_plan


def test_numeric_unshelved_line_field_removal_is_review_gated():
    visual = {
        'source_worksheet_name': 'Trend',
        'target_visual_type': 'LINE_CHART',
        'source_visual_evidence': {'rows': '', 'columns': ''},
        'target_context': {
            'calculations': [{'source_calculation_id': 'c', 'source_calculation_name': 'Sales'}],
            'fields': [
                {'source_field_id': 'd', 'source_field_name': 'Date', 'source_datatype': 'date'},
                {'source_field_id': 'f', 'source_field_name': 'Spurious Value', 'source_datatype': 'real'},
            ],
        },
    }
    vp = {'workbooks': [{'workbook_name': 'W', 'visuals': [visual]}]}
    dp = {'workbooks': [{'workbook_name': 'W', 'calculations': [{
        'source_calculation_id': 'c', 'source_calculation_name': 'Sales',
        'translation_status': 'GENERATED', 'validation_status': 'PASS',
        'dax_expression': 'SUM(\'Orders\'[Sales])', 'target_name': 'Sales',
    }]}]}
    result = sanitize_visual_plan(vp, dp)
    assert result['visuals_losing_field_bindings'], result
    assert visual['runtime_binding_review_required'] is True
    assert visual['developer_review_required'] is True
    assert 'Spurious Value' in visual['runtime_removed_fields']
