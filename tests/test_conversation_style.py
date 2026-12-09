import unittest
from ai_tutor.tutor.prompts import system_prompt


class ConversationStyleTests(unittest.TestCase):
    def test_mixed_language_allowed_in_both_modes(self):
        for lang, target in [('en','English'), ('es','Spanish')]:
            with self.subTest(lang=lang):
                study=system_prompt({'target_language':lang,'level':'A0'}, '{}', mode='study')
                free=system_prompt({'target_language':lang,'level':'A0'}, '{}', mode='free')
                self.assertIn(f'The student is learning {target}, not Russian',study)
                self.assertIn('mix them in one utterance at any level',study)
                self.assertIn('Never scold',study)
                self.assertIn('свободно смешивать',free)
                self.assertIn('Не запрещай смешение языков',free)
                for prompt in (study,free): self.assertIn('Input mode: speech',prompt)

    def test_free_has_no_study_memory_or_lesson_directive(self):
        p=system_prompt({'target_language':'en','level':'A0'}, 'private study memory',mode='free')
        self.assertIn('Это свободная беседа, а не урок',p)
        self.assertIn('не устраивай тесты, не оценивай прогресс',p)
        self.assertIn('реагируй на смысл сказанного',p)
        self.assertNotIn('private study memory',p)
        self.assertIn('Старые ответы репетитора могут быть ошибочны',p)

    def test_study_preserves_reference_and_scored_task_rules(self):
        p=system_prompt({'target_language':'es','level':'B1'}, 'study data')
        self.assertIn('Reference material',p)
        self.assertIn('scored task, assess its stated requirements separately',p)
        self.assertIn('study data',p)
        self.assertIn('latest student message',p)

    def test_beginner_free_language_policy_and_recovery(self):
        for lang in ('en','es'):
            for level in ('A0','A1','A2'):
                p=system_prompt({'target_language':lang,'level':level},'{}',mode='free')
                self.assertIn('Основной язык твоего ответа — русский',p)
                self.assertIn('Если ученик говорит, что плохо понимает язык, ответь сразу по-русски',p)
                self.assertIn('не исправляй русский и русские опечатки',p)
                self.assertIn('Только явная просьба ученика',p)
                self.assertIn('I want to talk about space.' if lang=='en' else 'Quiero hablar del espacio.',p)

    def test_advanced_free_no_beginner_lock(self):
        p=system_prompt({'target_language':'en','level':'C1'},'{}',mode='free')
        self.assertNotIn('Основной язык твоего ответа — русский',p)
        self.assertIn('Подбирай длину и сложность речи под уровень C1',p)

    def test_beginner_study_not_switch_after_mixed_phrase(self):
        p=system_prompt({'target_language':'en','level':'A0'},'{}',mode='study')
        self.assertIn('не переключай весь ответ на иностранный язык из-за смешанной фразы',p)
