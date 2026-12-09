import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from ai_tutor.memory.storage import Storage
from ai_tutor.tutor.curriculum import Curriculum
from ai_tutor.tutor.lesson import LessonEngine
from ai_tutor.tutor.knowledge import KnowledgeBase
from ai_tutor.tutor.exercise import ExerciseEngine, validate_exercise, grade_fixed, GRADE_PROMPT
from ai_tutor.tutor.engine import Tutor
from ai_tutor.memory.extraction import Memory
from test_lesson_session import FakeLLM

ROOT=Path(__file__).resolve().parents[1]

def task(kind='choice',prompt='Pick the greeting',**kw):
    return dict(kind=kind,prompt=prompt,items=[],options=['Hello','Yesterday'] if kind=='choice' else [],answers=['Hello'],hint='Think about a greeting.',criterion='Use a greeting.',**{}) | kw

class Model(FakeLLM):
    def __init__(self):super().__init__();self.outputs=[]
    def extract(self,system,user):
        self.extractions.append(json.loads(user));return json.dumps(self.outputs.pop(0)) if self.outputs else '{}'

class ExerciseTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'db';self.db=Storage(self.path);self.addCleanup(self.db.close)
        self.en=self.db.get_or_create_profile('en','en');self.es=self.db.get_or_create_profile('es','es')
        self.c=Curriculum(ROOT/'resources/curriculum',ROOT/'resources/knowledge');self.k=KnowledgeBase(ROOT/'resources/knowledge');self.llm=Model()
        self.lesson=LessonEngine(self.db,self.en,self.c);self.e=ExerciseEngine(self.lesson,self.llm,self.k)
        self.bid=self.lesson.current().id;self.lesson.advance(self.bid,'intro')

    def create(self,ex):
        self.llm.outputs.append(ex);return self.e.create(ex['kind'])

    def check_phase(self):self.lesson.advance(self.bid,'practice')

    def test_choice_private_persistence_and_duplicate_submit(self):
        item=self.create(task());self.assertNotIn('answers',item);self.assertNotIn('hint',item)
        other=Storage(self.path)
        try:
            ee=ExerciseEngine(LessonEngine(other,self.en,self.c),self.llm,self.k);self.assertEqual(ee.pending(),item)
            grade=ee.submit(item['id'],'1');self.assertEqual(grade['result'],'correct');self.assertEqual(grade['method'],'exact')
        finally:other.close()
        self.assertIsNone(self.e.pending());self.assertEqual(len(self.llm.extractions),1)
        self.assertEqual(self.e.history()[0]['grade']['result'],'correct')
        self.assertNotIn('answers',self.e.history()[0])
        with self.assertRaises(ValueError):self.e.submit(item['id'],'1')

    def test_isolation(self):
        item=self.create(task());other=ExerciseEngine(LessonEngine(self.db,self.es,self.c),self.llm,self.k)
        self.assertIsNone(other.pending())
        with self.assertRaises(ValueError):other.cancel(item['id'])
        with self.assertRaises(ValueError):self.e.create()

    def test_invalid_generation_preserves_state(self):
        self.llm.outputs=[task(options=['Hello','Hello']),{'bad':1}]
        with self.assertRaises(ValueError):self.e.create()
        self.assertIsNone(self.e.pending());self.assertEqual(self.lesson.status()['completed'],0)

    def test_compact_choice(self):
        self.llm.outputs=[dict(prompt='Choose a greeting',options=['Bye','Hello'],correct_index=1,hint='Meeting someone',criterion='Greeting')]
        item=self.e.create('choice')
        self.assertNotIn('correct_index',item)
        self.assertNotIn('answers',item)
        self.assertEqual(self.e.submit(item['id'],'2')['result'],'correct')

    def test_invalid_compact_choice_diagnostics(self):
        from contextlib import redirect_stdout
        from io import StringIO
        self.e.debug=True
        self.llm.outputs=[dict(prompt='Pick',options=['A','B'],correct_index=True,hint='Hint',criterion='Goal'), {'bad':1}]
        out=StringIO()
        with redirect_stdout(out), self.assertRaisesRegex(ValueError,'attempt 1: Invalid correct_index.*attempt 2: Invalid exercise fields'):
            self.e.create('choice')
        self.assertIn('[EXERCISE RAW - PRIVATE]',out.getvalue())
        self.assertIn('unexpected=',out.getvalue())
        self.assertIsNone(self.e.pending())
        self.assertEqual(self.lesson.status()['completed'],0)

    def test_invalid_grade_retry_and_alternative(self):
        item=self.create(task('translation','Translate: Привет!'))
        self.llm.outputs=[{'result':'correct','feedback':'ok','evidence':'not in answer'},{}]
        with self.assertRaises(ValueError):self.e.submit(item['id'],'Hi!')
        self.assertEqual(self.e.pending()['id'],item['id'])
        self.llm.outputs=[{'result':'correct','feedback':'Подходит.','evidence':'Hi!'}]
        self.assertEqual(self.e.submit(item['id'],'Hi!')['method'],'llm')

    def test_semantic_grading_uses_shared_explicit_task_rubric(self):
        from unittest.mock import patch
        item=self.create(task('free_response','Greet a friend.',criterion='Use a greeting.'))
        with patch.object(self.e,'_extract',return_value=json.dumps({'result':'correct','feedback':'Верно.','evidence':'Hi!'})) as extract:
            self.assertEqual(self.e.submit(item['id'],'Hi!')['result'],'correct')
        system,payload,schema=extract.call_args.args
        self.assertEqual(system,GRADE_PROMPT)
        self.assertIn('A short answer is fully correct if sufficient.',system)
        self.assertIn('Never lower a grade',system)
        self.assertEqual(json.loads(payload)['exercise']['prompt'],'Greet a friend.')
        self.assertEqual(json.loads(payload)['answer'],'Hi!')
        self.assertEqual(json.loads(payload)['exercise']['criterion'],'Use a greeting.')

    def test_hint_and_cancel(self):
        self.check_phase();item=self.create(task());self.assertEqual(self.e.hint(item['id']),task()['hint']);g=self.e.submit(item['id'],'1')
        self.assertTrue(g['hint_used']);self.assertEqual(g['readiness']['independent_correct'],0)
        x=self.create(task(prompt='A different question'));self.e.cancel(x['id']);self.assertIsNone(self.e.pending())
        self.assertFalse(self.e.readiness()['ready'])

    def test_gate_requires_three_and_production(self):
        self.check_phase()
        with self.assertRaises(ValueError):self.e.finish_check()
        for i in range(3):
            item=self.create(task(prompt=f'Greeting {i}'));self.e.submit(item['id'],'1')
        self.assertFalse(self.e.readiness()['ready'])
        item=self.create(task('free_response','Greet a person naturally'))
        self.llm.outputs=[{'result':'correct','feedback':'Верно','evidence':'Hello!'}]
        g=self.e.submit(item['id'],'Hello!');self.assertTrue(g['readiness']['ready'])
        self.assertEqual(self.e.finish_check()['completed'],1)

    def test_fixed_formats_and_alternatives(self):
        m=validate_exercise(task('match',items=['hello','bye'],options=['пока','привет'],answers=['1=B,2=A']))
        self.assertTrue(grade_fixed(m,'2=a, 1=b'));self.assertFalse(grade_fixed(m,'1=A,2=B'))
        with self.assertRaises(ValueError):grade_fixed(m,'1=B,2=B')
        r=validate_exercise(task('reorder',items=['I','am','here.'],answers=['I am here.']))
        self.assertTrue(grade_fixed(r,'I am here.'))
        with self.assertRaises(ValueError):grade_fixed(r,'I here.')
        f=validate_exercise(task('fill_blank','___!',answers=['Hello']))
        self.assertIsNone(grade_fixed(f,'Hi'))

    def test_tutor_gates_and_switch(self):
        t=Tutor(self.db,self.en,self.llm,None,self.k,Memory(self.db,self.llm),curriculum=self.c,play=False)
        self.llm.outputs=[task()];item=t.exercise_command('create')
        with self.assertRaises(ValueError):t.advance_lesson(self.bid,'practice')
        with self.assertRaises(ValueError):t.respond('hello')
        t.switch_mode('free')
        with self.assertRaises(ValueError):t.exercise_command('answer','1')
        t.switch_mode('study');t.controls.pause()
        with self.assertRaises(ValueError):t.exercise_command('answer','1')
        t.controls.resume();self.assertEqual(t.exercise_command('create'),item)
        self.assertEqual(t.exercise_command('answer','1')['result'],'correct')

    def test_schema_version(self):
        self.assertEqual(self.db.conn.execute('pragma user_version').fetchone()[0],10)
