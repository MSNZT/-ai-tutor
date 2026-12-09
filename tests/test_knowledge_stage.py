import unittest
from pathlib import Path
from ai_tutor.tutor.knowledge import KnowledgeBase
from ai_tutor.tutor.prompts import system_prompt


class KnowledgeStageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kb = KnowledgeBase(Path(__file__).resolve().parents[1] / 'resources/knowledge')

    def ids(self, text, language):
        return [card['id'] for card in self.kb.lookup(text, language)]

    def test_missing_be(self):
        self.assertEqual(self.ids('I fine', 'en')[0], 'be_present')
        self.assertIn('I am fine', self.kb.search('I fine', 'en'))

    def test_student(self):
        self.assertEqual(set(self.ids('yu student', 'en')), {'be_present', 'articles'})

    def test_agree(self):
        self.assertEqual(self.ids('Почему нельзя сказать I am agree?', 'en')[0], 'verb_be')

    def test_informal(self):
        self.assertEqual(self.ids('Чем отличаются gonna и going to?', 'en')[0], 'going_to')
        self.assertEqual(self.ids('wanna', 'en'), ['wanna'])
        self.assertIn('going to school', self.kb.search('gonna', 'en'))

    def test_spanish(self):
        self.assertEqual(self.ids('me gustan los libros', 'es')[0], 'gustar')
        self.assertIn('está muerto', self.kb.search('ser и estar', 'es'))
        self.assertEqual(self.ids('¿Cómo te llamas?', 'es')[0], 'introductions')

    def test_isolation_and_no_match(self):
        self.assertEqual(self.kb.search('gonna', 'es'), '')
        self.assertEqual(self.kb.search('weather forecast', 'en'), '')
        self.assertEqual(self.kb.search('candy', 'en'), '')
        self.assertEqual(self.kb.lookup('gonna', 'en', limit=0), [])

    def test_greetings_both_languages(self):
        for lang in ('en', 'es'):
            self.assertEqual(self.ids('Привет, начнём изучать?', lang)[0], 'greetings')

    def test_prompt(self):
        prompt = system_prompt({'target_language':'en','level':'A0'}, '{}')
        self.assertIn('Reference material', prompt)
        self.assertIn('latest student message', prompt)


if __name__ == '__main__':
    unittest.main()
