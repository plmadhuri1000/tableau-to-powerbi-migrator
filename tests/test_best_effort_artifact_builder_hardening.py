"""Focused safety regression tests for best-effort artifact materialization."""
import importlib.util
from pathlib import Path

import pytest

MODULE = Path(__file__).resolve().parents[1] / 'src' / 'best_effort_artifact_builder.py'
spec = importlib.util.spec_from_file_location('best_effort_artifact_builder', MODULE)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def test_mismatched_single_workbook_never_inherits_other_dax():
    assert mod.workbook_for_name({'workbooks': [{'workbook_name': 'Other'}]}, 'Target') is None


def test_duplicate_workbook_names_rejected():
    with pytest.raises(ValueError, match='Ambiguous workbook'):
        mod.workbook_for_name({'workbooks': [{'workbook_name': 'A'}, {'workbook_name': 'A'}]}, 'A')


def test_missing_dax_suppresses_review_visual_not_promotes():
    # This simulates a review visual whose model calculations were never migrated.
    from unittest.mock import patch
    visual = {'workbooks': [{'workbook_name': 'A', 'visuals': [
        {'status': 'REVIEW_REQUIRED', 'source_worksheet_name': 'Sheet 1', 'target_visual_type': 'TABLE'}
    ], 'dashboards': [{'visuals': [{'status': 'REVIEW_REQUIRED'}]}]}]}
    inputs = [ {'workbooks': [{'workbook_name': 'A', 'field_mappings': []}]},
               {'workbooks': [{'workbook_name': 'B', 'calculations': []}]}, visual ]
    with patch.object(mod, 'load_json', side_effect=inputs):
        _, actual, report = mod.prepare_best_effort_plans(Path('/unused'))
    v = actual['workbooks'][0]['visuals'][0]
    assert v['status'] == 'REVIEW_REQUIRED'
    assert v['artifact_suppression_reason'] == 'MISSING_WORKBOOK_DAX_PLAN'
    assert actual['workbooks'][0]['dashboards'][0]['visuals'][0]['status'] == 'REVIEW_REQUIRED'
    assert report['visuals'][0]['reason'] == 'MISSING_WORKBOOK_DAX_PLAN'


def test_malformed_filter_is_deferred():
    assert mod.prepare_filter_for_artifact('bad filter', {}) is None
    assert mod.prepare_filter_for_artifact({'binding': ['bad']}, {}) is None


def test_invalid_json_plan_rejected(tmp_path):
    p = tmp_path / 'broken.json'
    p.write_text('{"workbooks":{}}')
    with pytest.raises(ValueError, match='Invalid plan structure'):
        mod.load_json(p)
