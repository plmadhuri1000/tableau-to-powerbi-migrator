import copy
import unittest
from src import visual_agent, visual_review_resolver, powerbi_artifact_generator, dax_agent, dax_review_resolver
from src.visual_type_contract import PBIR_SUPPORTED_TYPES, unsupported_visual_type_reason

class SixFileWriterContractTests(unittest.TestCase):
    def test_writer_and_review_share_one_support_set(self):
        self.assertEqual(set(powerbi_artifact_generator.VISUAL_TYPES), set(PBIR_SUPPORTED_TYPES))
        self.assertEqual(set(visual_review_resolver.SUPPORTED_VISUAL_TYPES), set(PBIR_SUPPORTED_TYPES))

    def test_prompt_excludes_unwritable_card_and_map(self):
        prompt=visual_agent.build_visual_system_prompt()
        section=prompt.split('18. Return target_visual_type',1)[1].split('18a.',1)[0]
        self.assertNotIn('\nCARD\n',section)
        self.assertNotIn('\nMAP\n',section)
        self.assertIn('\nMULTI_ROW_CARD\n',section)
        self.assertEqual(unsupported_visual_type_reason('CARD'),'TARGET_VISUAL_TYPE_NOT_WRITABLE:CARD')

    def test_dax_empty_result_cannot_be_generated(self):
        calculation={'planned_status':'PLANNED','semantic_review_reasons':[]}
        ai={'status':'GENERATED','dax_expression':'   '}
        audit={'status':'PASS'}
        self.assertEqual(dax_agent.determine_final_translation_status(calculation,ai,audit),'REVIEW_REQUIRED')

    def test_dax_review_empty_candidate_denied(self):
        calc={'translation_status':'REVIEW_REQUIRED','candidate_dax_expression':'  ','validation_status':'PASS'}
        permitted,blockers,_=dax_review_resolver.safe_validated_candidate(calc,set())
        self.assertFalse(permitted)
        self.assertIn('NO_CANDIDATE_DAX',blockers)

if __name__ == '__main__': unittest.main()

class LegacyVisualReviewTests(unittest.TestCase):
    def test_legacy_unsupported_type_marked_for_review(self):
        source={'visual_key':'V1','source_worksheet_name':'Legacy','review_reasons':[],
                'target_context':{'fields':[],'calculations':[]},'source_visual_evidence':{}}
        ai={'status':'PLANNED','target_visual_type':'GAUGE','title':'Legacy'}
        plan=visual_agent.assemble_visual_plan(source,ai)
        self.assertEqual(plan['status'],'REVIEW_REQUIRED')
        self.assertIn('TARGET_VISUAL_TYPE_NOT_WRITABLE:GAUGE',plan['review_reasons'])

    def test_prior_type_review_reason_does_not_block_proven_normalization(self):
        item={'target_visual_type':'MULTI_ROW_CARD','review_reasons':['TARGET_VISUAL_TYPE_NOT_WRITABLE:CARD']}
        self.assertEqual(visual_review_resolver.check_existing_review_reasons(item),[])
