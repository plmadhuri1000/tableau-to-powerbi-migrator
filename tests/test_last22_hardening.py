import json
from decimal import Decimal
from pathlib import Path
import pytest

from src import pattern_library, review_gate, tableau_aggregate_eval
from src import calculate_values, discovery, agent_examples, visual_type_contract
from src import complexity_assessment, model_enrichment, run_manifest


def test_pattern_library_duplicate_ids(tmp_path):
    path = tmp_path / 'patterns.json'
    item = {'id':'same','tableau':'SUM([A])','dax':'SUM([A])','status':'NEEDS_REVIEW'}
    path.write_text(json.dumps({'patterns':[item,item]}))
    with pytest.raises(ValueError, match='duplicate'):
        pattern_library.load_patterns(path)


def test_pattern_library_requires_list(tmp_path):
    path = tmp_path / 'patterns.json'
    path.write_text(json.dumps({'patterns': {}}))
    with pytest.raises(ValueError, match='list'):
        pattern_library.load_patterns(path)


def test_invalid_signoff_never_overwritten(tmp_path):
    path = review_gate.signoff_path(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text('{bad json')
    original = path.read_bytes()
    with pytest.raises(ValueError, match='existing sign-offs'):
        review_gate.add_signoff(tmp_path, issue_id='ISSUE', signed_off_by='Developer', note='Validated')
    assert path.read_bytes() == original


def test_nonfinite_numeric_input_rejected():
    assert tableau_aggregate_eval._to_decimal(float('nan')) is None
    assert tableau_aggregate_eval._to_decimal('Infinity') is None
    assert tableau_aggregate_eval._to_decimal(Decimal('-Infinity')) is None


def test_unsafe_xml_dtd_rejected():
    with pytest.raises(ValueError, match='DTD'):
        discovery.parse_workbook(b'<!DOCTYPE workbook [<!ENTITY x "abc">]><workbook />')


def test_malformed_parity_checks_rejected():
    with pytest.raises(ValueError, match='list'):
        calculate_values.rows_for({'calculation_checks':'bad'})


def test_missing_visual_type_not_promoted():
    assert visual_type_contract.unsupported_visual_type_reason('LINE_CHART') is None
    assert visual_type_contract.unsupported_visual_type_reason(None) is not None


def test_model_metadata_root_rejected():
    with pytest.raises(ValueError, match='metadata'):
        model_enrichment.collect_field_properties([])


def test_invalid_manifest_retry_parameters(tmp_path):
    with pytest.raises(ValueError, match='attempts'):
        run_manifest._replace_with_retry(tmp_path/'a', tmp_path/'b', attempts=0)


def test_unknown_evidence_string_handled():
    assert complexity_assessment.contains_any(1234, ['123'])
    assert agent_examples.select_batch_examples('dax', [], limit=None) == ''
