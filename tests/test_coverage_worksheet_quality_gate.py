import json
from report_coverage_audit import audit_report

def test_placeholder_projections_are_not_counted_as_verified(tmp_path):
    path = tmp_path/'visual.json'
    path.write_text(json.dumps({'visual': {'visualType': 'lineChart', 'query': {'queryState': {'Y': {'projections':[{'bad': 'placeholder'}]}}}}}))
    result=audit_report(tmp_path, 1)
    assert result['bound_data_visual_objects'] == 1
    assert result['structurally_projected_data_visual_objects'] == 0
    assert result['worksheet_identity_coverage_verified'] is False
    assert 'VERIFIED_PROJECTION_COUNT_BELOW_SOURCE_WORKSHEETS' in result['issues']

def test_empty_expected_does_not_divide_by_zero(tmp_path):
    result=audit_report(tmp_path, 0)
    assert result['structurally_projected_visual_ratio'] is None
