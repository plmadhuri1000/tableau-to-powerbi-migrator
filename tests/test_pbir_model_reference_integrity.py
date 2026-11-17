import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from powerbi_artifact_generator import semantic_model_symbol_index, validate_visual_model_references


class PbirModelReferenceIntegrityTests(unittest.TestCase):
    def test_index_supports_quoted_table_and_measure_names(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / 'definition' / 'tables'
            folder.mkdir(parents=True)
            (folder / 'Sales.tmdl').write_text("table 'Sales Data'\n\tcolumn 'Order Date'\n\tmeasure 'Sales'' Total' = SUM(1)\n")
            symbols = semantic_model_symbol_index(Path(root))
            self.assertIn('Order Date', symbols['Sales Data']['Column'])
            self.assertIn("Sales' Total", symbols['Sales Data']['Measure'])

    def test_missing_measure_is_rejected(self):
        visual = {'visual': {'query': {'queryState': {'Y': {'projections': [
            {'field': {'Measure': {'Expression': {'SourceRef': {'Entity': 'Orders'}}, 'Property': 'Missing'}}}
        ]}}}}}
        issues = validate_visual_model_references(visual, {'Orders': {'Column': {'Sales'}, 'Measure': {'Total'}}}, Path('v.json'))
        self.assertEqual(len(issues), 1)
        self.assertIn('Orders.Missing', issues[0])

    def test_valid_column_and_measure(self):
        visual = {'visual': {'query': {'queryState': {
            'Category': {'projections': [{'field': {'Column': {'Expression': {'SourceRef': {'Entity': 'Orders'}}, 'Property': 'Date'}}}]},
            'Y': {'projections': [{'field': {'Measure': {'Expression': {'SourceRef': {'Entity': 'Measures'}}, 'Property': 'Sales'}}}]}
        }}}}
        symbols = {'Orders': {'Column': {'Date'}, 'Measure': set()}, 'Measures': {'Column': set(), 'Measure': {'Sales'}}}
        self.assertEqual(validate_visual_model_references(visual, symbols, Path('v.json')), [])

    def test_aggregated_column_reference(self):
        visual = {'visual': {'query': {'queryState': {'Y': {'projections': [{'field': {'Aggregation': {
            'Expression': {'Column': {'Expression': {'SourceRef': {'Entity': 'Orders'}}, 'Property': 'Profit'}}, 'Function': 0
        }}}]}}}}}
        symbols = {'Orders': {'Column': {'Profit'}, 'Measure': set()}}
        self.assertEqual(validate_visual_model_references(visual, symbols, Path('v.json')), [])
        symbols['Orders']['Column'].clear()
        self.assertEqual(len(validate_visual_model_references(visual, symbols, Path('v.json'))), 1)


if __name__ == '__main__':
    unittest.main()
