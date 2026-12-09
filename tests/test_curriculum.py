import json
from pathlib import Path
import tempfile
import unittest
from ai_tutor.tutor.curriculum import Curriculum, LEVELS

ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / 'resources/curriculum'
KNOWLEDGE = ROOT / 'resources/knowledge'
COUNTS = dict(zip(LEVELS, (18, 42, 42, 46, 50, 50)))


class CurriculumTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = Curriculum(PATH, KNOWLEDGE)

    def test_counts_and_levels(self):
        for lang in ('en', 'es'):
            self.assertEqual(len(self.c.blocks(lang)), 248)
            self.assertEqual(len(self.c.blocks(lang, kind='grammar')), 124)
            for level, count in COUNTS.items():
                self.assertEqual(len(self.c.blocks(lang, level)), count)

    def test_progression(self):
        for lang in ('en', 'es'):
            done = set()
            for b in self.c.blocks(lang):
                self.assertEqual(self.c.next_block(lang, done), b)
                done.add(b.id)
            self.assertIsNone(self.c.next_block(lang, done))

    def test_isolation(self):
        self.assertEqual(self.c.next_block('es', {'en.greetings'}).id, 'es.greetings')
        self.assertEqual(self.c.get('en.introductions').prerequisites, ('en.greetings',))
        self.assertIsNone(self.c.next_block('en', set(), 'A1'))

    def test_prompt(self):
        text = self.c.get('en.introductions').prompt_context()
        self.assertIn('What’s your name?', text)
        self.assertNotIn('Present Perfect', text)
        self.assertIn('Skills to practice', text)
        lexical = self.c.get('en.c1.t01').prompt_context()
        self.assertIn('Lexical targets:', lexical)
        self.assertIn('subject to', lexical)
        self.assertNotIn('en.c1.t02', lexical)

    def test_bad_language_level_kind(self):
        for lang, level, kind in [('ru', None, None), ('en', 'C2', None), ('en', None, 'foo')]:
            with self.assertRaises(ValueError):
                self.c.blocks(lang, level, kind)

    def test_level_transition(self):
        for lang in ('en', 'es'):
            done = {b.id for b in self.c.blocks(lang, 'A0')}
            self.assertEqual(self.c.next_block(lang, done).level, 'A1')
            self.assertIsNone(self.c.next_block(lang, done, 'C1'))

    def test_lexical_and_skill_coverage(self):
        for lang in ('en', 'es'):
            for level in LEVELS:
                blocks = self.c.blocks(lang, level)
                self.assertTrue(any(b.lexical_targets for b in blocks))
                self.assertTrue(any(b.kind == 'grammar' for b in blocks))
                self.assertTrue(any(b.kind == 'listening' for b in blocks))
                self.assertTrue(any(b.kind == 'writing' for b in blocks))
            self.assertIn('inversion', self.c.get('en.c1.g01').grammar.lower())
            self.assertIn('subjuntivo', ' '.join(b.grammar for b in self.c.blocks('es','B1')))

    def test_grammar_coverage(self):
        for lang in ('en', 'es'):
            for block in self.c.blocks(lang, kind='grammar'):
                self.assertEqual(block.knowledge_ids[0], 'course.' + block.id)

    def test_reject_invalid_data(self):
        changes = [lambda d: d['blocks'][0].update(prerequisites=['en.identity']),
                   lambda d: d['blocks'][0].update(knowledge_ids=['missing']),
                   lambda d: d['blocks'][1].update(id=d['blocks'][0]['id']),
                   lambda d: d['blocks'][0].update(examples=[]),
                   lambda d: d['blocks'][0].update(level='C2'),
                   lambda d: d['blocks'][0].update(kind='invalid'),
                   lambda d: d['blocks'][0].update(lexical_targets=['same','same']),
                   lambda d: d['blocks'][0].update(kind='grammar',grammar=''),
                   lambda d: d.update(blocks=[b for b in d['blocks'] if b['level']!='C1'])]
        for change in changes:
            with tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp)
                en = json.loads((PATH/'en.json').read_text())
                change(en)
                (target/'en.json').write_text(json.dumps(en))
                (target/'es.json').write_bytes((PATH/'es.json').read_bytes())
                with self.assertRaises(ValueError):
                    Curriculum(target, KNOWLEDGE)


if __name__ == '__main__':
    unittest.main()
