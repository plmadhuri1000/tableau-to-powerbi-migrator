from src import powerbi_artifact_generator as gen


def _visual(reasons):
    return {"status":"REVIEW_REQUIRED", "target_visual_type":"LINE_CHART",
            "source_visual_evidence":{"rows":"[Category]"}, "review_reasons":reasons}


def test_unresolved_axis_can_use_source_evidenced_table_preview(monkeypatch):
    monkeypatch.setattr(gen, "explicit_review_table_state", lambda *a: {"Values":{"projections":[{"queryRef":"T.Category"}]}})
    assert gen.safe_review_preview(_visual(["AXIS_BINDING_UNRESOLVED"]), {})


def test_axis_with_missing_filter_does_not_preview(monkeypatch):
    monkeypatch.setattr(gen, "explicit_review_table_state", lambda *a: {"Values":{"projections":[{"queryRef":"T.Category"}]}})
    assert not gen.safe_axis_review_table_preview(_visual(["AXIS_BINDING_UNRESOLVED", "FILTER_MEMBERS_MISSING"]), {})


def test_axis_with_unresolved_calculation_does_not_preview(monkeypatch):
    monkeypatch.setattr(gen, "explicit_review_table_state", lambda *a: {"Values":{"projections":[{"queryRef":"T.Category"}]}})
    assert not gen.safe_axis_review_table_preview(_visual(["AXIS_BINDING_UNRESOLVED", "CALCULATION_NOT_MATERIALIZABLE"]), {})


def test_axis_without_real_projection_not_preview(monkeypatch):
    monkeypatch.setattr(gen, "explicit_review_table_state", lambda *a: None)
    assert not gen.safe_axis_review_table_preview(_visual(["AXIS_BINDING_UNRESOLVED"]), {})
