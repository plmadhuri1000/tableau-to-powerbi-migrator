import json
from pathlib import Path
from src.runtime_safe_artifact_builder import sanitize_visual_plan, load_json
from src.powerbi_artifact_generator import validate_project
import pytest


def test_missing_dax_workbook_cannot_be_auto_promoted():
    visual = {"source_worksheet_name": "Sheet 1", "visual_key":"x", "target_context": {"calculations": [{"source_calculation_id":"c1"}]}}
    plan = {"workbooks": [{"workbook_name":"Book A", "visuals":[visual]}]}
    report = sanitize_visual_plan(plan, {"workbooks": []})
    assert visual["developer_review_required"] is True
    assert "MISSING_DAX_WORKBOOK_PLAN" in visual["runtime_binding_review_reasons"]
    assert report["visuals_sanitized"]


def test_runtime_load_json_rejects_array(tmp_path):
    path=tmp_path/'test.json'
    path.write_text('[]')
    with pytest.raises(ValueError, match='Expected a JSON object'):
        load_json(path)


def test_validator_reports_invalid_pbir_visual(tmp_path):
    pbip=tmp_path/'p.pbip'
    report=tmp_path/'r.Report'
    semantic=tmp_path/'s.SemanticModel'
    (report/'definition'/'pages'/'p1'/'visuals'/'v1').mkdir(parents=True)
    (semantic/'definition'/'tables').mkdir(parents=True)
    (report/'definition'/'pages'/'p1'/'page.json').write_text('{}')
    (report/'definition'/'pages'/'pages.json').write_text('{"pageOrder":["p1"]}')
    (report/'definition'/'pages'/'p1'/'visuals'/'v1'/'visual.json').write_text('{"name":"wrong","visual":{}}')
    (semantic/'definition'/'tables'/'t.tmdl').write_text('table T')
    result=validate_project(pbip,report,semantic)
    assert any('name/folder mismatch' in issue for issue in result['issues'])
    assert any('Missing PBIR visualType' in issue for issue in result['issues'])
    assert result['visuals_inspected'] == 1
