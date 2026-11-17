"""A review-only scatter preview requires two explicitly authored measure axes."""
import importlib.util
import sys
from pathlib import Path
from unittest.mock import patch
import unittest

path = Path(__file__).resolve().parents[1] / 'src' / 'powerbi_artifact_generator.py'
sys.path.insert(0, str(path.parent))
spec = importlib.util.spec_from_file_location('scatter_module', path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

class ScatterReviewEvidence(unittest.TestCase):
    def test_explicit_independent_axes(self):
        x = ({'name': 'x'}, 'SUM')
        y = ({'name': 'y'}, 'SUM')
        def shelves(_v, side):
            return [x] if side == 'columns' else [y]
        def projected(binding, aggregation, _sem):
            return {'queryRef': binding['name']}
        visual = {'status':'REVIEW_REQUIRED','target_visual_type':'SCATTER','review_reasons':[]}
        with patch.dict(module.VISUAL_TYPES, {'SCATTER': 'scatterChart'}), \
            patch.object(module,'shelf_bindings',side_effect=shelves), \
            patch.object(module,'is_measure',return_value=True), \
            patch.object(module,'is_axis_scaffold_calculation',return_value=False), \
            patch.object(module,'projection',side_effect=projected), \
            patch.object(module,'query_state',return_value={'X':{'projections':[1]},'Y':{'projections':[2]}}), \
            patch.object(module,'lacks_renderable_tableau_marks',return_value=False):
            self.assertTrue(module.safe_review_preview(visual,{}))
            with patch.object(module,'shelf_bindings',side_effect=lambda v, side: [x] if side == 'columns' else []):
                self.assertFalse(module.safe_review_preview(visual,{}))
            with patch.object(module,'projection',return_value={'queryRef':'same'}):
                self.assertFalse(module.safe_review_preview(visual,{}))

if __name__ == '__main__':
    unittest.main()
