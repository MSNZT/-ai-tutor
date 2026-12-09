import json
from pathlib import Path
import unittest
from ai_tutor.tutor.curriculum import Curriculum, LEVELS
from ai_tutor.tutor.knowledge import KnowledgeBase, normalize

ROOT = Path(__file__).resolve().parents[1]


class GrammarRagTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kb = KnowledgeBase(ROOT / 'resources/knowledge')
        cls.course = Curriculum(ROOT / 'resources/curriculum', ROOT / 'resources/knowledge')

    def test_exact_card_for_every_grammar_block(self):
        for lang in ('en', 'es'):
            for block in self.course.blocks(lang, kind='grammar'):
                with self.subTest(block=block.id):
                    doc, = self.kb.by_ids(lang, block.knowledge_ids[:1])
                    self.assertEqual(doc['block_id'], block.id)
                    self.assertEqual(doc['level'], block.level)
                    self.assertIn(block.title, doc['text'])
                    self.assertTrue(all(ex in doc['text'] for ex in block.examples))
                    self.assertGreater(len(doc['text']), 120)
                    self.assertTrue(any(normalize(alias) for alias in doc['aliases']))

    def test_each_title_retrievable(self):
        for lang in ('en', 'es'):
            for block in self.course.blocks(lang, kind='grammar'):
                with self.subTest(block=block.id):
                    self.assertIn(block.knowledge_ids[0], [d['id'] for d in self.kb.lookup(block.title,lang,limit=4)])

    def test_explicit_context_for_short_reply(self):
        block = self.course.get('en.c1.g01')
        result = self.kb.search('yes', 'en', knowledge_ids=block.knowledge_ids)
        self.assertIn('Rule [course.en.c1.g01]', result)
        self.assertIn('subject–auxiliary inversion', result)
        self.assertNotIn('course.en.c1.g01', self.kb.search('yes', 'en'))

    def test_question_and_lesson_share_limited_slots(self):
        block = self.course.get('en.c1.g01')
        result = self.kb.search('wanna', 'en', limit=2, knowledge_ids=block.knowledge_ids)
        self.assertIn('Rule [wanna]', result)
        self.assertIn('Rule [course.en.c1.g01]', result)
        self.assertEqual(result.count('Rule ['), 2)
        self.assertNotIn('Rule [', self.kb.search('yes', 'en', limit=0, knowledge_ids=block.knowledge_ids))

    def test_comparison_question_keeps_both_relevant_rules(self):
        block = self.course.blocks('en')[0]
        result = self.kb.search('Покажи разницу между Present Simple и Present Continuous.', 'en', knowledge_ids=block.knowledge_ids)
        self.assertIn('Rule [course.en.a1.g16]', result)
        self.assertIn('Rule [present_simple]', result)
        self.assertEqual(result.count('Rule ['),2)
        self.assertNotIn('Rule [greetings]',result)

    def test_isolation_and_deduplication(self):
        id = 'course.en.c1.g01'
        self.assertEqual(len(self.kb.by_ids('en', [id, id])), 1)
        with self.assertRaises(KeyError):
            self.kb.by_ids('es', [id])
        result = self.kb.search('Negative inversion', 'en', knowledge_ids=[id])
        self.assertEqual(result.count('Rule [course.en.c1.g01]'), 1)

    def test_new_named_topics(self):
        for lang, query, expected in (
            ('en', 'What is negative inversion?', 'course.en.c1.g01'),
            ('en', 'Explain cleft sentences', 'course.en.c1.g03'),
            ('en', 'second conditional', 'course.en.b1.g05'),
            ('es', 'pretérito perfecto compuesto', 'course.es.a2.g04'),
            ('es', 'subjuntivo deseos', 'course.es.b1.g15'),
            ('es', 'de haberlo sabido', 'course.es.c1.g02'),
        ):
            with self.subTest(query=query):
                self.assertIn(expected, [x['id'] for x in self.kb.lookup(query, lang)])

if __name__ == '__main__':
    unittest.main()
