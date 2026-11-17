import json
from pathlib import Path

from report_coverage_audit import audit_report
from review_signoff import _atomic_text


def test_final_manifest_identity_partition(tmp_path):
    (tmp_path / 'artifact_manifest.json').write_text(json.dumps({'summary': {
        'worksheet_visual_keys_generated':['a'], 'worksheet_visuals_generated':1,
        'worksheet_visual_preview_keys':['b'], 'worksheet_visual_previews_generated':1,
        'worksheet_visual_keys_suppressed':['c'], 'worksheet_visuals_suppressed':1,
    }}))
    report = audit_report(tmp_path, expected_worksheets=3)
    assert report['worksheet_identity_coverage_verified'] is True
    assert report['worksheet_identity_groups']['worksheet_visual_preview_keys'] == ['b']
    assert report['runtime_parity_verified'] is False


def test_duplicate_across_final_categories_is_not_verified(tmp_path):
    (tmp_path / 'artifact_manifest.json').write_text(json.dumps({'summary': {
        'worksheet_visual_keys_generated':['a'], 'worksheet_visuals_generated':1,
        'worksheet_visual_preview_keys':['a'], 'worksheet_visual_previews_generated':1,
        'worksheet_visual_keys_suppressed':[], 'worksheet_visuals_suppressed':0,
    }}))
    report = audit_report(tmp_path, expected_worksheets=2)
    assert not report['worksheet_identity_coverage_verified']
    assert 'OVERLAPPING_WORKSHEET_IDENTITIES' in report['issues']


def test_no_manifest_does_not_claim_verified(tmp_path):
    assert not audit_report(tmp_path, expected_worksheets=0)['worksheet_identity_coverage_verified']


def test_atomic_text_replaces_document(tmp_path):
    target = tmp_path / 'documentation' / 'documentation_manifest.json'
    _atomic_text(target, '{"value": 1}')
    _atomic_text(target, '{"value": 2}')
    assert json.loads(target.read_text()) == {'value': 2}
    assert not list(target.parent.glob('*.tmp'))
