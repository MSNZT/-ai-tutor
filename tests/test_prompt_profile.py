import os
import unittest
from unittest.mock import patch
from ai_tutor.tutor.prompts import system_prompt
from ai_tutor.tutor.exercise import GRADE_PROMPT, grading_prompt
from ai_tutor.tutor.prompt_profile import active_profile, COMPACT_GRADE, COMPACT_PLAN


class PromptProfileTests(unittest.TestCase):
    def test_opt_in_and_spanish_unchanged(self):
        en={'target_language':'en','level':'A0'}
        es={'target_language':'es','level':'A0'}
        with patch.dict(os.environ, {'AI_TUTOR_PROMPT_PROFILE':'v1'}):
            previous=system_prompt(en, '{}', mode='free')
            spanish=system_prompt(es, '{}', mode='free')
            self.assertEqual(grading_prompt('en'),GRADE_PROMPT)
        with patch.dict(os.environ, {'AI_TUTOR_PROMPT_PROFILE':'compact-v2'}):
            new=system_prompt(en, '{}', mode='free')
            self.assertLess(len(new),len(previous))
            self.assertEqual(system_prompt(es, '{}', mode='free'),spanish)
            self.assertEqual(grading_prompt('es'),GRADE_PROMPT)
            self.assertEqual(grading_prompt('en'),COMPACT_GRADE)
            self.assertIn('отсутствии переводов',new)
            self.assertNotIn('космос',new.lower())

    def test_invalid_profile_rejected(self):
        with patch.dict(os.environ, {'AI_TUTOR_PROMPT_PROFILE':'typo'}):
            with self.assertRaises(ValueError): active_profile()

    def test_free_has_no_private_learning_memory(self):
        with patch.dict(os.environ, {'AI_TUTOR_PROMPT_PROFILE':'compact-v2'}):
            profile={'target_language':'en','level':'B2'}
            self.assertNotIn('private',system_prompt(profile,'private',mode='free'))
            self.assertIn('private',system_prompt(profile,'private',mode='study'))

    def test_real_router_uses_profile(self):
        # Reuse the production engine fixture without registering its test class twice.
        from test_orchestrator import OrchestratorTests
        fixture=OrchestratorTests('test_course_explanation_has_full_context')
        fixture.setUpClass();fixture.setUp()
        try:
            with patch.dict(os.environ, {'AI_TUTOR_PROMPT_PROFILE':'compact-v2'}):
                fixture.t.refresh_prompt()
                fixture.turn('Почему she works?', 'chat')
                self.assertEqual(fixture.model.structured[-1][0],COMPACT_PLAN)
                self.assertEqual(fixture.t.last_metrics['context_scope'],'chat')
        finally: fixture.doCleanups()

