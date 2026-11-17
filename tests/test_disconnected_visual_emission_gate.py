"""Disconnected physical source columns must not be published as broken PBIR visuals."""
import importlib.util
import tempfile
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

MODULE_PATH = Path(__file__).resolve().parents[1] / 'src' / 'powerbi_artifact_generator.py'
sys.path.insert(0, str(MODULE_PATH.parent))
spec = importlib.util.spec_from_file_location('visual_gate_module', MODULE_PATH)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

class DisconnectedVisualEmissionGateTests(unittest.TestCase):
    def test_withholds_disconnected_columns_and_records_review(self):
        doc = {'name': 'test-visual', 'visual': {'visualType': 'tableEx', 'query': {'queryState': {'Values': {'projections': [{'field': {'Column': {'Expression': {'SourceRef': {'Entity': 'a'}}, 'Property': 'id'}}}, {'field': {'Column': {'Expression': {'SourceRef': {'Entity': 'b'}}, 'Property': 'id'}}}]}}}}}
        review = []
        with tempfile.TemporaryDirectory() as t:
            schemas = {'page': 'page-schema', 'visual': 'visual-schema'}
            with patch.object(module, 'hex_id', return_value='page-1'), patch.object(module, 'visual_json', return_value=doc):
                _, count, keys = module.write_page(Path(t), schemas, 'test', 800, 600, [({'visual_key': 'V1', 'source_worksheet_name': 'Broken'}, {})], {'emitted_relationship_edges': [], 'parameters': {}}, review)
            self.assertEqual(count, 0)
            self.assertEqual(keys, set())
            self.assertEqual(review[0]['code'], 'VISUAL_WITHHELD_RELATIONSHIP_PATH_MISSING')
            self.assertFalse(list(Path(t).rglob('visual.json')))

if __name__ == '__main__':
    unittest.main()
