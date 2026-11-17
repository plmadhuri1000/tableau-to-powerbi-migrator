"""Generic PBIR query-role safety tests for emitted native visuals."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from powerbi_artifact_generator import (
    column_projection,
    validate_visual_payload,
    visual_role_issues,
    visual_json,
    query_state,
)


def _payload(kind, state):
    return {
        "name": "visual1",
        "position": {"x": 0, "y": 0, "width": 250, "height": 200},
        "visual": {"visualType": kind, "query": {"queryState": state}},
    }


def _projection(name="Value"):
    return column_projection("Data", name, None)


def test_valid_cartesian_roles_pass():
    state = {"Category": {"projections": [_projection("Category")]},
             "Y": {"projections": [column_projection("Data", "Amount", "sum")]}}
    assert visual_role_issues("lineChart", state) == []
    assert validate_visual_payload(_payload("lineChart", state), Path("visual.json")) == []


def test_wrong_visual_role_is_a_validation_error():
    state = {"Values": {"projections": [_projection()]}}
    issues = validate_visual_payload(_payload("lineChart", state), Path("visual.json"))
    assert any("missing required PBIR role: Category" in issue for issue in issues)
    assert any("missing required PBIR role: Y" in issue for issue in issues)


def test_empty_role_is_not_a_real_binding():
    issues = visual_role_issues("pieChart", {"Category": {"projections": []},
                                                   "Y": {"projections": [_projection()]}})
    assert any("Category" in issue for issue in issues)


def test_same_measure_scatter_axes_are_rejected():
    point = column_projection("Data", "Amount", "avg")
    state = {"X": {"projections": [point]}, "Y": {"projections": [point]}}
    assert any("same field" in issue for issue in visual_role_issues("scatterChart", state))


def test_aggregated_projection_requires_native_query_ref():
    aggregate = column_projection("Data", "Amount", "sum")
    aggregate.pop("nativeQueryRef")
    state = {"Values": {"projections": [aggregate]}}
    issues = validate_visual_payload(_payload("tableEx", state), Path("visual.json"))
    assert any("nativeQueryRef" in issue for issue in issues)


def test_non_aggregate_table_projection_does_not_set_drill_state():
    assert "active" not in column_projection("Data", "Name", None)


def test_invalid_cartesian_request_is_not_written_as_native_chart():
    # If the source only binds one measure, do not invent an axis or produce
    # a chart which passes basic JSON checks but displays empty in Desktop.
    semantic = {"tables": {"Data": {}}, "calc_map": {}, "parameters": {}}
    visual = {
        "target_visual_type": "LINE_CHART",
        "source_visual_evidence": {"rows": "[ds].[sum:Amount:qk]"},
        "target_context": {"fields": [{"source_field_id": "[Amount]", "source_role": "measure",
                                      "target_table": "Data", "target_column": "Amount",
                                      "mapping_status": "PLANNED"}],
                           "calculations": [], "parameters": []},
    }
    assert query_state(visual, "lineChart", semantic) is None
    assert visual_json(visual, {"x": 0, "y": 0, "width": 250, "height": 200,
                                "z": 0, "tabOrder": 0}, "https://example.org/schema.json", semantic) is None
