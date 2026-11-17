"""Canonical Tableau bindings must not be replaced by AI guesses."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from powerbi_artifact_generator import binding_index, shelf_bindings


def canonical(source='ds', table='Orders', column='Amount'):
    return dict(binding_kind='FIELD', source_id=source,
                source_field_id='[Amount]', target_table=table,
                target_column=column, source_datatype='real')


def contextual(source='ds', table='Orders', column='Amount'):
    return dict(source_id=source, source_field_id='[Amount]',
                target_table=table, target_column=column,
                mapping_status='PLANNED')


def visual(canon=None, context=None):
    return {'source_visual_evidence': {
        'rows': '[ds].[sum:Amount:qk]', 'row_axis': canon,
        'mark_encodings': [], 'filters': []},
        'target_context': {'fields': context or []}}


class CanonicalPrecedenceTests(unittest.TestCase):
    def test_ai_wrong_target_does_not_override_canonical(self):
        found = shelf_bindings(visual(canonical(), [contextual(table='Wrong')]), 'rows')
        self.assertEqual(found[0][0]['target_table'], 'Orders')
        self.assertEqual(found[0][0]['target_column'], 'Amount')

    def test_ai_may_enrich_compatible_canonical_record(self):
        result = binding_index(visual(canonical(), [contextual()]))
        self.assertEqual(result[('ds', '[Amount]')]['mapping_status'], 'PLANNED')
        self.assertEqual(result[('ds', '[Amount]')]['source_datatype'], 'real')

    def test_ai_fallback_when_canonical_binding_missing(self):
        found = shelf_bindings(visual(None, [contextual()]), 'rows')
        self.assertEqual(found[0][0]['target_table'], 'Orders')

    def test_conflicting_ai_only_targets_are_ambiguous(self):
        found = shelf_bindings(visual(None, [contextual(), contextual(table='Returns')]), 'rows')
        self.assertFalse(found)

    def test_conflicting_canonical_sources_not_assumed_equivalent(self):
        v = visual(canonical(), [contextual(source='second', table='Returns')])
        self.assertNotIn('[Amount]', binding_index(v))

if __name__ == '__main__':
    unittest.main()
