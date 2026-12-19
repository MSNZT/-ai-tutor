"""Placement and context-boundary regressions from the real-model baseline."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from ai_tutor.memory.storage import Storage
from ai_tutor.memory.extraction import Memory
from ai_tutor.tutor.curriculum import Curriculum, LEVELS
from ai_tutor.tutor.knowledge import KnowledgeBase
from ai_tutor.tutor.lesson import LessonEngine
from ai_tutor.tutor.engine import Tutor
from ai_tutor.tutor.context import build_context, visible_exercise, exercise_reference
from test_lesson_session import FakeLLM

ROOT = Path(__file__).resolve().parents[1]


class ContextBoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.curriculum = Curriculum(ROOT/'resources/curriculum', ROOT/'resources/knowledge')
        cls.knowledge = KnowledgeBase(ROOT/'resources/knowledge')

    def setUp(self):
        tmp = TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.db = Storage(Path(tmp.name)/'tutor.db'); self.addCleanup(self.db.close)

    def tutor(self, language='en', level='A0', mode='study'):
        profile = self.db.get_or_create_profile(f'{language}-{level}', language, level)
        llm = FakeLLM()
        return Tutor(self.db, profile, llm, None, self.knowledge, Memory(self.db, llm),
                     curriculum=self.curriculum, play=False, board_enabled=True, adaptive=True, mode=mode)

    def test_all_placements_in_both_languages(self):
        for lang in ('en', 'es'):
            for level in LEVELS:
                with self.subTest(lang=lang, level=level):
                    p = self.db.get_or_create_profile(f'{lang}-{level}', lang, level)
                    engine = LessonEngine(self.db, p, self.curriculum)
                    status = engine.status()
                    skipped = sum(len(self.curriculum.blocks(lang, lv)) for lv in LEVELS[:LEVELS.index(level)])
                    self.assertEqual(status['current']['level'], level)
                    self.assertEqual(status['placement_skipped'], skipped)
                    self.assertEqual(status['completed'], 0)
                    self.assertEqual(status['percent'], 0)
                    self.assertEqual(sum(r['status']=='placement_skipped' for r in engine.map()), skipped)
        self.assertEqual(self.db.conn.execute('select count(*) from lesson_progress').fetchone()[0], 0)

    def test_placement_keeps_real_old_completion_and_resumes(self):
        p = self.db.get_or_create_profile('learner', 'en', 'A0')
        with self.db.conn:
            self.db.conn.execute("insert into lesson_progress(profile_id,block_id,phase,evidence) values(?,?,'completed','existing evidence')", (p['id'], 'en.greetings'))
        p = self.db.get_or_create_profile('learner', 'en', 'B1')
        e = LessonEngine(self.db, p, self.curriculum)
        self.assertEqual(e.completed(), {'en.greetings'})
        self.assertEqual(e.status()['placement_skipped'], 101)
        first = e.current()
        e.advance(first.id, 'intro')
        self.assertEqual(LessonEngine(self.db, p, self.curriculum).status()['current']['phase'], 'practice')
        self.assertEqual(e.status()['completed'], 1)

    def test_chat_has_no_implicit_course_examples(self):
        t = self.tutor()
        ref = build_context(t, 'Покажи разницу между Present Simple и Present Continuous.').reference
        self.assertIn('Course navigation only', ref)
        self.assertIn('Rule [present_simple]', ref)
        self.assertNotIn('Course background', ref)
        self.assertNotIn('Could you say that again', ref)
        self.assertNotIn('Adaptive evidence', ref)
        self.assertNotIn('Lesson vocabulary candidates', ref)

    def test_explicit_course_scope_contains_learning_evidence(self):
        t = self.tutor('es', 'B1')
        before = t.lesson.status()
        ctx = build_context(t, 'Продолжим', scope='course')
        self.assertIn(t.lesson.current().prompt_context(), ctx.reference)
        self.assertIn('Adaptive evidence', ctx.reference)
        self.assertEqual(t.lesson.status(), before)
        with redirect_stdout(StringIO()): t.respond('Продолжим', scope='course')
        self.assertEqual(t.last_metrics['context_scope'], 'course')
        self.assertEqual(t.lesson.status(), before)

    def test_scope_and_pending_are_separate(self):
        t = self.tutor()
        pending = {'id': 42}
        with self.assertRaises(ValueError): build_context(t, 'Продолжим', scope='course', pending=pending)
        ctx = build_context(t, 'Что такое space?', pending=pending)
        self.assertIn('ordinary conversation, not an exercise answer', ctx.reference)
        self.assertNotIn('Course background', ctx.reference)
        with self.assertRaises(ValueError): build_context(t, 'text', scope='unknown')
        t.switch_mode('free')
        with self.assertRaises(ValueError): build_context(t, 'Продолжим', scope='course')
        ref = build_context(t, 'Что такое space?').reference
        self.assertNotIn('Course navigation', ref)
        self.assertIn('Personal facts require evidence', ref)

    def test_visible_task_projection_does_not_expose_private_fields(self):
        pending={'id':42,'phase':'check','kind':'choice','prompt':'How are you?',
                 'items':[], 'options':['Fine','Bye'],'answers':['SECRET'],
                 'hint':'PRIVATE_HINT','criterion':'PRIVATE_CRITERION'}
        visible=visible_exercise(pending)
        self.assertEqual(visible['prompt'],'How are you?')
        self.assertEqual(visible['options'],['Fine','Bye'])
        ref=exercise_reference(pending,assisted=True)
        for private in ('SECRET','PRIVATE_HINT','PRIVATE_CRITERION'):
            self.assertNotIn(private,ref)
        self.assertIn('Do not reveal the correct option',ref)

    def test_effective_study_level_not_lower_than_placement(self):
        t = self.tutor('en', 'B1')
        self.assertEqual(t.lesson.current().level, 'B1')
        self.assertIn('level B1', t.prompt)
        t.switch_mode('free')
        self.assertIn('Уровень: B1', t.prompt)
