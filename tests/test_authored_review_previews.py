"""Review-only recovery must use Tableau-authored marks, not ambient context."""
from unittest.mock import patch
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import powerbi_artifact_generator as g


def _visual(t):
    return {"status":"REVIEW_REQUIRED", "target_visual_type":t,
            "source_visual_evidence":{"mark_encodings":[{"channel":"COLOR","source_column":"[Category]"},
                                                {"channel":"ANGLE","source_column":"[Sales]"}]}}


def test_pie_preview_requires_authored_category_and_measure():
    v=_visual('PIE_CHART')
    category=({'name':'Category'}, None)
    measure=({'name':'Sales'}, 'SUM')
    state={'Category':{'projections':[{'queryRef':'Category'}]},'Y':{'projections':[{'queryRef':'Sales'}]}}
    with patch.object(g,'lacks_renderable_tableau_marks',return_value=False), \
         patch.object(g,'shelf_bindings',return_value=[]), \
         patch.object(g,'mark_bindings',side_effect=lambda v, roles: [category] if 'COLOR' in roles else [measure]), \
         patch.object(g,'measure_names_bindings',return_value=[]), \
         patch.object(g,'is_measure',side_effect=lambda b,a: b['name']=='Sales'), \
         patch.object(g,'is_axis_scaffold_calculation',return_value=False), \
         patch.object(g,'projection',side_effect=lambda b,a,s:{'queryRef':b['name']}), \
         patch.object(g,'query_state',return_value=state):
        assert g.safe_review_preview(v,{}) is True


def test_pie_preview_does_not_use_contextual_measure_only():
    v=_visual('DONUT_CHART')
    category=({'name':'Category'}, None)
    with patch.object(g,'lacks_renderable_tableau_marks',return_value=False), \
         patch.object(g,'shelf_bindings',return_value=[]), \
         patch.object(g,'mark_bindings',side_effect=lambda v,roles:[category] if 'COLOR' in roles else []), \
         patch.object(g,'measure_names_bindings',return_value=[]), \
         patch.object(g,'is_measure',return_value=False), \
         patch.object(g,'projection',return_value={'queryRef':'category'}):
        assert g.safe_review_preview(v,{}) is False


def test_kpi_preview_requires_explicit_marks_measure():
    v=_visual('KPI')
    measure=({'name':'Sales'},'SUM')
    with patch.object(g,'lacks_renderable_tableau_marks',return_value=False), \
         patch.object(g,'measure_names_bindings',return_value=[]), \
         patch.object(g,'mark_bindings',return_value=[measure]), \
         patch.object(g,'is_measure',return_value=True), \
         patch.object(g,'is_axis_scaffold_calculation',return_value=False), \
         patch.object(g,'projection',return_value={'queryRef':'Sales'}):
        assert g.safe_review_preview(v,{}) is True
    with patch.object(g,'lacks_renderable_tableau_marks',return_value=False), \
         patch.object(g,'measure_names_bindings',return_value=[]), \
         patch.object(g,'mark_bindings',return_value=[]):
        assert g.safe_review_preview(v,{}) is False
