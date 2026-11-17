"""Authoritative Tableau source-series selection cannot be partially emitted."""
import unittest
from unittest.mock import patch
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import powerbi_artifact_generator as g


class CompoundAndSeriesIntegrityTests(unittest.TestCase):
    def test_nested_compound_pills_preserve_source_order(self):
        a, b, c = ('[source].[sum:A:qk]', '[source].[sum:B:qk]', '[source].[sum:C:qk]')
        self.assertEqual(g._exact_additive_compound_tokens(f'({a} + ({b} + {c}))'), [a, b, c])

    def test_arithmetic_or_incomplete_compounds_are_not_assumed_to_be_axes(self):
        a, b = '[source].[sum:A:qk]', '[source].[sum:B:qk]'
        for expr in (f'({a} - {b})', f'{a} / {b}', f'({a} + )',
                     f'({a} + ({b})', f'{a} + ABS({b})', f'{a} + {b} * 2'):
            with self.subTest(expr=expr):
                self.assertEqual(g._exact_additive_compound_tokens(expr), [])

    def test_generic_line_does_not_drop_unresolved_selected_measure(self):
        visual = {'target_visual_type': 'LINE_CHART',
                  'source_visual_evidence': {'rows': '[source].[Multiple Values]',
                                             'columns': '[source].[mn:Date:qk]'}}
        a = {'_kind': 'field', 'source_role': 'measure', 'binding_status': 'PLANNED'}
        b = {'_kind': 'field', 'source_role': 'measure', 'binding_status': 'PLANNED'}
        category = {'_kind': 'field', 'source_role': 'dimension', 'mapping_status': 'PLANNED',
                    'target_table': 'Fact', 'target_column': 'Date'}
        def projector(binding, aggregation, semantic):
            if binding is b:
                return None
            return {'field': {'Measure': {'Property': 'A'}}, 'queryRef': 'Fact.A'} if binding is a else {'queryRef': 'Fact.Date'}
        with patch.object(g, 'measure_names_bindings', return_value=[(a, 'sum'), (b, 'sum')]), \
             patch.object(g, 'shelf_bindings', side_effect=lambda v, shelf: [(category, 'mn')] if shelf == 'columns' else []), \
             patch.object(g, 'projection', side_effect=projector):
            self.assertIsNone(g.query_state(visual, 'lineChart', {'tables': {'Fact'}}))

    def test_dimension_countd_uses_exact_validated_aggregate(self):
        b = {'_kind': 'calculation', 'source_calculation_id': '[Conditional ID]',
             'source_role': 'dimension', 'binding_status': 'REVIEW_REQUIRED'}
        semantic = {'tables': {'MigrationMeasures'}, 'aggregate_calc_map': {
            ('[Conditional ID]', 'countd'): {'table': 'MigrationMeasures', 'name': 'Distinct IDs'}}}
        projected = g.complete_explicit_measure_projections([(b, 'ctd')], semantic)
        self.assertIsNotNone(projected)
        self.assertEqual(projected[0]['queryRef'], 'MigrationMeasures.Distinct IDs')

    def test_dimension_aggregate_never_uses_unverified_calculation(self):
        b = {'_kind': 'calculation', 'source_calculation_id': '[Conditional ID]',
             'source_role': 'dimension', 'binding_status': 'REVIEW_REQUIRED'}
        self.assertIsNone(g.complete_explicit_measure_projections([(b, 'ctd')], {
            'tables': {'MigrationMeasures'}, 'aggregate_calc_map': {}}))
        self.assertIsNone(g.complete_explicit_measure_projections([(b, 'avg')], {
            'tables': {'MigrationMeasures'}, 'aggregate_calc_map': {
                ('[Conditional ID]', 'avg'): {'table': 'MigrationMeasures', 'name': 'Incorrect Average'}}}))

    def test_combo_does_not_drop_unresolved_selected_measure(self):
        visual = {'target_visual_type': 'LINE_CLUSTERED_COLUMN_COMBO_CHART',
                  'source_visual_evidence': {'rows': '[source].[Multiple Values]',
                                             'columns': '[source].[mn:Date:qk]'}}
        a = {'_kind': 'field', 'source_role': 'measure', 'binding_status': 'PLANNED'}
        b = {'_kind': 'field', 'source_role': 'measure', 'binding_status': 'PLANNED'}
        category = {'_kind': 'field', 'source_role': 'dimension', 'mapping_status': 'PLANNED',
                    'target_table': 'Fact', 'target_column': 'Date'}
        with patch.object(g, 'measure_names_bindings', return_value=[(a, 'sum'), (b, 'sum')]), \
             patch.object(g, 'shelf_bindings', side_effect=lambda v, shelf: [(category, 'mn')] if shelf == 'columns' else []), \
             patch.object(g, 'projection', side_effect=lambda binding, aggregation, semantic: None if binding is b else {'queryRef': 'Fact.A' if binding is a else 'Fact.Date'}):
            self.assertIsNone(g.query_state(visual, 'lineClusteredColumnComboChart', {'tables': {'Fact'}}))


if __name__ == '__main__':
    unittest.main()
