"""A diagnostic preview can never change meaning through a generic fallback."""
from src import powerbi_artifact_generator as gen

SEMANTIC = {"tables": ["Orders"], "calc_map": {}, "aggregate_calc_map": {}, "date_part_map": {}, "parameters": {}}
POS = {"x": 0, "y": 0, "width": 200, "height": 100}


def test_calculation_diagnostic_with_no_physical_fields_cannot_become_chart(monkeypatch):
    monkeypatch.setattr(gen, "review_mark_chart_fallback", lambda *args: ("lineChart", {"Category": {"projections": [{"queryRef":"Orders.X"}]}}))
    monkeypatch.setattr(gen, "review_table_fallback_state", lambda *args: {"Values": {"projections": [{"queryRef": "Orders.X"}]}})
    visual = {"target_visual_type": "TABLE", "developer_review_required": True,
              "_calculation_diagnostic_preview": True, "source_visual_evidence": {}, "target_context": {"fields": []},
              "source_worksheet_name":"X"}
    assert gen.visual_json(visual, POS, "https://example.com/schema", SEMANTIC) is None


def test_unfiltered_diagnostic_with_no_authored_fields_cannot_become_chart(monkeypatch):
    monkeypatch.setattr(gen, "review_mark_chart_fallback", lambda *args: ("lineChart", {"Y": {"projections": [{"queryRef":"Orders.X"}]}}))
    monkeypatch.setattr(gen, "review_table_fallback_state", lambda *args: {"Values": {"projections": [{"queryRef": "Orders.X"}]}})
    visual = {"target_visual_type": "TABLE", "developer_review_required": True,
              "_partial_review_preview": True, "_unfiltered_diagnostic_preview": True,
              "source_visual_evidence": {}, "target_context": {"fields": []}, "source_worksheet_name":"X"}
    assert gen.visual_json(visual, POS, "https://example.com/schema", SEMANTIC) is None


def test_partial_table_preview_never_uses_dependency_fallback(monkeypatch):
    monkeypatch.setattr(gen, "review_mark_chart_fallback", lambda *args: ("lineChart", {"Y": {"projections": [{"queryRef": "Orders.X"}]}}))
    monkeypatch.setattr(gen, "review_table_fallback_state", lambda *args: {"Values": {"projections": [{"queryRef": "Orders.X"}]}})
    visual = {"target_visual_type": "TABLE", "developer_review_required": True,
              "_partial_review_preview": True, "source_visual_evidence": {},
              "target_context": {"fields": []}, "source_worksheet_name": "X"}
    assert gen.visual_json(visual, POS, "https://example.com/schema", SEMANTIC) is None
