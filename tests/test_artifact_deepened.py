"""Targeted regression tests for structural integrity of Power BI visuals."""
from pathlib import Path
import pytest
from powerbi_artifact_generator import validate_visual_payload
from runtime_safe_artifact_builder import sanitize_visual_plan


def valid_visual():
    return {
        'name':'v1', 'position':{'x':0,'y':0,'width':200,'height':120},
        'visual':{'visualType':'tableEx','query':{'queryState':{
            'Values':{'projections':[{'field':{'Column':{'Property':'Revenue'}},'queryRef':'Orders.Revenue'}]}
        }}}
    }

def test_valid_visual_projection():
    assert validate_visual_payload(valid_visual(), Path('visual.json')) == []

def test_missing_query_reference_detected():
    d = valid_visual()
    del d['visual']['query']['queryState']['Values']['projections'][0]['queryRef']
    assert any('Invalid PBIR projection' in e for e in validate_visual_payload(d, Path('visual.json')))

def test_nonfinite_geometry_detected():
    d = valid_visual()
    d['position']['width'] = float('nan')
    assert any('invalid width' in e for e in validate_visual_payload(d, Path('visual.json')))

def test_invalid_visual_plan_entries_rejected():
    with pytest.raises(ValueError, match='JSON object'):
        sanitize_visual_plan({'workbooks':[{'workbook_name':'a','visuals':[None]}]}, {'workbooks':[]})
