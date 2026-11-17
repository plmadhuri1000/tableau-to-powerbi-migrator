"""Regression: identical worksheet titles across distinct workbooks remain isolated."""
import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from runtime_safe_artifact_builder import sanitize_visual_plan


def test_removed_calculation_audit_does_not_leak_across_workbooks():
    def visual(source_id):
        return {
            'source_worksheet_name': 'KPI', 'target_visual_type': 'TABLE',
            'target_context': {'fields': [], 'calculations': [
                {'source_calculation_id': source_id, 'source_calculation_name': source_id}
            ]},
        }

    plan = {'workbooks': [
        {'workbook_name': 'Alpha', 'visuals': [visual('alpha_missing')]},
        {'workbook_name': 'Beta', 'visuals': [visual('beta_missing')]},
    ]}
    dax = {'workbooks': [
        {'workbook_name': 'Alpha', 'calculations': []},
        {'workbook_name': 'Beta', 'calculations': []},
    ]}
    report = sanitize_visual_plan(plan, dax)
    assert [e['removed'] for e in report['visuals_losing_calculation_bindings']] == [1, 1]
    assert plan['workbooks'][0]['visuals'][0]['runtime_removed_calculations'] == ['alpha_missing']
    assert plan['workbooks'][1]['visuals'][0]['runtime_removed_calculations'] == ['beta_missing']


def test_named_workbook_cannot_borrow_another_workbooks_dax():
    from runtime_safe_artifact_builder import workbook_for_name
    assert workbook_for_name({'workbooks': [{'workbook_name': 'Other', 'calculations': []}]}, 'Target') is None
    assert workbook_for_name({'workbooks': [{'calculations': []}]}, 'Target') is not None


def test_ambiguous_workbook_names_raise():
    import pytest
    from runtime_safe_artifact_builder import workbook_for_name
    with pytest.raises(ValueError, match='Ambiguous'):
        workbook_for_name({'workbooks': [{'workbook_name': 'A'}, {'workbook_name': 'A'}]}, 'A')
