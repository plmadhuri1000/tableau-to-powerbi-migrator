from src.visual_review_resolver import calculation_is_axis_scaffold


def _visual():
    return {"source_visual_evidence": {
        "rows": "[Calculation_123]", "columns": "",
        "mark_encodings": [], "filters": []}}


def test_constant_min_axis_is_layout_scaffold():
    assert calculation_is_axis_scaffold(_visual(), {
        "source_calculation_id": "[Calculation_123]", "source_formula": "MIN(0)"})


def test_window_max_axis_is_not_automatically_ignored():
    assert not calculation_is_axis_scaffold(_visual(), {
        "source_calculation_id": "[Calculation_123]", "source_formula": "WINDOW_MAX(SUM([Sales])) * 1.1"})
