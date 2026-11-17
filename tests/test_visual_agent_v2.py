import json
import unittest
from src import visual_agent

class VisualAgentSecondPassTests(unittest.TestCase):
    def decision(self, key, typ='LINE_CHART'):
        return dict(visual_key=key, status='PLANNED', target_visual_type=typ,
                    title='AI title', rationale='Mapping', review_notes=[])

    def test_lowercase_visual_type_is_normalized(self):
        d=self.decision('a',' line_chart ')
        result=visual_agent.parse_visual_batch_response(json.dumps({'visual_decisions':[d]}),
                            [{'visual_key':'a','source_worksheet_name':'Sheet A'}])
        self.assertEqual(result[0]['target_visual_type'],'LINE_CHART')
        self.assertEqual(result[0]['title'],'Sheet A')

    def test_duplicate_plan_keys_rejected(self):
        with self.assertRaisesRegex(ValueError,'duplicate'):
            visual_agent.validate_visual_coverage([{'visual_key':'a'}, {'visual_key':'b'}],
                        [{'visual_key':'a'}, {'visual_key':'a'}])

    def test_duplicate_source_keys_rejected(self):
        with self.assertRaisesRegex(ValueError,'duplicate'):
            visual_agent.validate_visual_coverage([{'visual_key':'a'}, {'visual_key':'a'}],
                        [{'visual_key':'a'}])

    def test_unrecognized_visual_type_not_guessed(self):
        with self.assertRaisesRegex(ValueError,'Invalid target visual type'):
            visual_agent.parse_visual_batch_response(json.dumps({'visual_decisions':[self.decision('a','CUSTOM_CHART')]}),
                        [{'visual_key':'a'}])

if __name__=='__main__':unittest.main()
