"""Relationship validation must reflect final PBIR emission, not a stale review label."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from artifact_validator import validate_plan_coverage


class RelationshipPartitionTests(unittest.TestCase):
    def check_case(self, original_code, emitted_keys, suppressed_keys, expected_code, blocker):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            payloads = {
                'planning/model_plan.json': {'workbooks': [{'tables': []}]},
                'planning/visual_plan.json': {'workbooks': [{'visuals': [{'status': 'REVIEW_REQUIRED'}]}]},
                'powerbi_artifact/artifact_manifest.json': {
                    'summary': {
                        'worksheet_visuals_generated': len(emitted_keys),
                        'worksheet_visual_keys_generated': emitted_keys,
                        'worksheet_visual_previews_generated': 0,
                        'worksheet_visual_preview_keys': [],
                        'worksheet_visuals_suppressed': len(suppressed_keys),
                        'worksheet_visual_keys_suppressed': suppressed_keys,
                    },
                    'review_items': [{'code': original_code, 'visual_key': 'V001',
                                      'source': 'Example', 'tables': ['A', 'B']}],
                },
            }
            for name, content in payloads.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(content), encoding='utf-8')
            issues = []
            validate_plan_coverage(root, {'visuals': [], 'pages': []}, {'tables': []}, issues)
            matching = [i for i in issues if i.get('code') == expected_code]
            self.assertEqual(len(matching), 1, issues)
            self.assertEqual(bool(matching[0].get('deployment_blocker')), blocker)

    def test_stale_emitted_label_is_withheld_when_suppressed(self):
        self.check_case('VISUAL_EMITTED_RELATIONSHIP_PATH_MISSING', [], ['V001'],
                        'VISUAL_WITHHELD_RELATIONSHIP_PATH_MISSING', False)

    def test_stale_withheld_label_is_error_when_emitted(self):
        self.check_case('VISUAL_WITHHELD_RELATIONSHIP_PATH_MISSING', ['V001'], [],
                        'VISUAL_EMITTED_RELATIONSHIP_PATH_MISSING', True)

    def test_unaccounted_relationship_identity_is_error(self):
        self.check_case('VISUAL_WITHHELD_RELATIONSHIP_PATH_MISSING', [], [],
                        'RELATIONSHIP_REVIEW_VISUAL_KEY_UNACCOUNTED', True)


if __name__ == '__main__':
    unittest.main()
