import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from visual_agent import extract_tableau_shelf_references, build_source_visual_evidence

class CompoundShelfEvidenceTests(unittest.TestCase):
    def test_three_independent_pills_from_nested_tableau_shelf(self):
        expression = '([ds].[usr:Calculation_42:ok] / ([ds].[none:Customer Name:nk] / [ds].[max:Order Date:qk]))'
        self.assertEqual(extract_tableau_shelf_references(expression), [
            '[ds].[usr:Calculation_42:ok]',
            '[ds].[none:Customer Name:nk]',
            '[ds].[max:Order Date:qk]',
        ])

    def test_compound_axis_retains_parts_without_approving_expression(self):
        expression = '([ds].[usr:Calculation_42:ok] / [ds].[none:Customer Name:nk])'
        evidence = build_source_visual_evidence(
            {'rows': expression, 'columns': '[ds].[none:Customer Name:nk]', 'filters': []},
            {}, {}, {}, {},
        )
        self.assertEqual(evidence['rows'], expression)
        self.assertTrue(evidence['compound_row_axis'])
        self.assertEqual(len(evidence['row_axis_components']), 2)
        self.assertEqual(evidence['row_axis']['binding_kind'], 'UNRESOLVED')
        self.assertFalse(evidence['compound_column_axis'])

    def test_plain_pill_preserves_single_axis_resolution(self):
        expression = '[ds].[none:Customer Name:nk]'
        evidence = build_source_visual_evidence(
            {'rows': expression, 'filters': []}, {}, {}, {}, {},
        )
        self.assertEqual(len(evidence['row_axis_components']), 1)
        self.assertEqual(evidence['row_axis']['source_field_id'], '[Customer Name]')
        self.assertFalse(evidence['compound_row_axis'])

if __name__ == '__main__':
    unittest.main()
