import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from powerbi_artifact_generator import annotate_migrated_visual, physical_worksheet_visual_inventory


class PbirWorksheetProvenanceTests(unittest.TestCase):
    def test_annotates_native_source_without_changing_visual(self):
        doc = {'visual': {'visualType': 'lineChart'}}
        annotate_migrated_visual(doc, {'visual_key': 'v1', 'source_worksheet_name': 'Any', '_partial_review_preview': False})
        self.assertEqual(doc['visual']['visualType'], 'lineChart')
        self.assertEqual(len(doc['annotations']), 3)
        self.assertIn({'name': 'TableauReviewPreview', 'value': 'false'}, doc['annotations'])

    def test_preview_is_separate_from_native(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / 'definition/pages/page/visuals'
            for name, preview in [('a', False), ('b', True)]:
                target = folder / name
                target.mkdir(parents=True)
                doc = {'visual': {'visualType': 'tableEx'}}
                annotate_migrated_visual(doc, {'visual_key': name, 'source_worksheet_name': name, '_partial_review_preview': preview})
                (target / 'visual.json').write_text(json.dumps(doc))
            result = physical_worksheet_visual_inventory(Path(root))
            self.assertEqual(result['native_keys'], ['a'])
            self.assertEqual(result['preview_keys'], ['b'])
            self.assertEqual(result['issues'], [])

    def test_duplicate_key_with_conflicting_modes_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / 'definition/pages/page/visuals'
            for name, preview in [('one', False), ('two', True)]:
                target = folder / name
                target.mkdir(parents=True)
                doc = {}
                annotate_migrated_visual(doc, {'visual_key': 'same', 'source_worksheet_name': 'Same', '_partial_review_preview': preview})
                (target / 'visual.json').write_text(json.dumps(doc))
            result = physical_worksheet_visual_inventory(Path(root))
            self.assertTrue(result['issues'])


if __name__ == '__main__':
    unittest.main()
