"""Pilot tests use the real SQLite and course engine. No MLX required."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import redirect_stdout
from io import StringIO
import unittest
from ai_tutor.memory.storage import Storage
from ai_tutor.memory.extraction import Memory
from ai_tutor.tutor.engine import Tutor
from ai_tutor.tutor.curriculum import Curriculum
from ai_tutor.tutor.knowledge import KnowledgeBase
from ai_tutor.tutor.lesson import LessonEngine
from ai_tutor.tutor.exercise import ExerciseEngine
from ai_tutor.tutor.context import build_context
from test_exercise import Model, task

ROOT=Path(__file__).resolve().parents[1]

class PilotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.curr=Curriculum(ROOT/'resources/curriculum',ROOT/'resources/knowledge')
        cls.knowledge=KnowledgeBase(ROOT/'resources/knowledge')

    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'tutor.db';self.db=Storage(self.path);self.addCleanup(self.db.close)
        self.profile=self.db.get_or_create_profile('English','en','A0');self.model=Model()
        self.lesson=LessonEngine(self.db,self.profile,self.curr)
        self.engine=ExerciseEngine(self.lesson,self.model,self.knowledge,adaptive=True,pedagogy=True)

    def active(self):return self.lesson.status()['current']
    def private(self,item):return json.loads(self.engine._row(item['id'])['payload'])
    def answer(self, item=None, answer=None, hint=False):
        item=item or self.engine.create();ex=self.private(item)
        if hint:self.engine.hint(item['id'])
        return self.engine.submit(item['id'],ex['answers'][0] if answer is None else answer)

    def test_complete_two_units_with_every_objective_and_no_llm(self):
        for block, practice_count, check_count in [('en.greetings',4,8),('en.introductions',2,4)]:
            self.assertEqual(self.active()['id'],block)
            for i in range(practice_count):
                item=self.engine.create();self.assertEqual(item['kind'],'choice');self.assertNotIn('pedagogy',item);self.assertNotIn('answers',item)
                grade=self.answer(item);self.assertEqual(grade['result'],'correct')
                self.assertEqual(self.active()['phase'],'check' if i==practice_count-1 else 'practice')
            for i in range(check_count):
                item=self.engine.create();self.assertEqual(item['kind'],'free_response');self.assertFalse(item['options'])
                grade=self.answer(item);self.assertEqual(grade['method'],'exact')
                if i<check_count-1:
                    self.assertEqual(self.active()['id'],block);self.assertFalse(grade['readiness']['ready'])
                else:self.assertTrue(grade['readiness']['ready'])
        self.assertEqual(self.lesson.completed(),{'en.greetings','en.introductions'})
        self.assertEqual(self.active()['id'],'en.numbers');self.assertEqual(self.model.extractions,[])

    def test_wrong_recognition_rotates_and_retries_only_failed_goal(self):
        item=self.engine.create();p=self.private(item)
        wrong=next(x for x in item['options'] if x not in p['answers'])
        grade=self.answer(item,wrong);self.assertEqual(grade['result'],'incorrect');self.assertIn('Hello!',grade['feedback'])
        retry=self.engine.create();self.assertNotEqual(item['prompt'],retry['prompt']);self.assertEqual(self.private(retry)['pedagogy']['goal'],'greet')
        self.answer(retry);self.assertEqual(self.private(self.engine.create())['pedagogy']['goal'],'farewell')

    def test_hint_and_failed_production_do_not_count(self):
        for _ in range(4):self.answer()
        self.answer(hint=True)
        status=self.engine.pedagogy.status('en.greetings','check');self.assertEqual(status['objectives'][0]['passed_tasks'],[])
        self.answer();self.assertEqual(len(self.engine.pedagogy.status('en.greetings','check')['objectives'][0]['passed_tasks']),1)
        item=self.engine.create();self.model.outputs=[{'result':'incorrect','feedback':'Это прощание, а не приветствие.','evidence':'Bye!'}]
        self.answer(item,'Bye!');self.assertEqual(self.engine.pedagogy.status('en.greetings','check')['objectives'][0]['passed_tasks'],[])
        self.assertFalse(self.engine.readiness()['ready'])
        with self.assertRaises(ValueError):self.engine.finish_check()

    def test_valid_unlisted_answer_is_semantically_graded(self):
        for _ in range(4):self.answer()
        item=self.engine.create();self.model.outputs=[{'result':'correct','feedback':'Hi there! подходит для приветствия.','evidence':'Hi there!'}]
        grade=self.answer(item,'Hi there!');self.assertEqual(grade['method'],'llm');self.assertEqual(grade['result'],'correct')
        self.assertEqual(len(self.model.extractions),1)

    def test_persistence_restart_and_profile_isolation(self):
        self.answer();pending=self.engine.create();other=Storage(self.path)
        try:
            reopened=ExerciseEngine(LessonEngine(other,self.profile,self.curr),self.model,self.knowledge,adaptive=True,pedagogy=True)
            self.assertEqual(reopened.pending(),pending)
            self.assertTrue(reopened.pedagogy.status('en.greetings','practice')['objectives'][0]['ready'])
            p=other.get_or_create_profile('Other','en','A0');new=ExerciseEngine(LessonEngine(other,p,self.curr),self.model,self.knowledge,adaptive=True,pedagogy=True)
            self.assertIsNone(new.pending());self.assertFalse(new.pedagogy.status('en.greetings','practice')['objectives'][0]['ready'])
        finally:other.close()

    def test_legacy_and_vocabulary_do_not_count(self):
        legacy=ExerciseEngine(self.lesson,self.model,self.knowledge,adaptive=True)
        self.model.outputs=[task(prompt='Выбери приветствие.')];item=legacy.create('choice');legacy.submit(item['id'],'Hello')
        item=self.engine.create_vocabulary_choice([['hello','привет'],['bye','пока']]);self.engine.submit(item['id'],'привет')
        self.assertFalse(self.engine.pedagogy.status('en.greetings','practice')['objectives'][0]['ready'])
        self.assertEqual(self.private(self.engine.create())['pedagogy']['goal'],'greet')

    def test_pilot_context_scope_and_manual_bypass(self):
        t=Tutor(self.db,self.profile,self.model,None,self.knowledge,Memory(self.db,self.model),curriculum=self.curr,play=False,board_enabled=True,adaptive=True,pedagogy=True)
        self.assertNotIn('Учебные цели текущего урока',build_context(t,'Привет').reference)
        self.assertIn('Учебные цели текущего урока',build_context(t,'Продолжим',scope='course').reference)
        with self.assertRaises(ValueError):t.advance_lesson('en.greetings','intro')
        self.assertEqual(t.lesson.status()['current']['phase'],'intro')

    def test_explicit_kind_cannot_bypass_plan(self):
        with self.assertRaises(ValueError):self.engine.create('free_response')
        self.assertEqual(self.active()['phase'],'intro');self.assertIsNone(self.engine.pending())
        self.assertEqual(self.engine.create('choice')['kind'],'choice')

    def test_spanish_and_optout_unchanged(self):
        p=self.db.get_or_create_profile('Spanish','es','A0')
        es=ExerciseEngine(LessonEngine(self.db,p,self.curr),self.model,self.knowledge,adaptive=True,pedagogy=True)
        self.assertIsNone(es.pedagogy)
        legacy=ExerciseEngine(self.lesson,self.model,self.knowledge,adaptive=True)
        self.assertIsNone(legacy.pedagogy)

    def test_pilot_benchmark_through_desktop(self):
        from ai_tutor.desktop import DesktopSession
        import importlib.util
        spec=importlib.util.spec_from_file_location('pilot_runner',ROOT/'scripts/evaluate_tutor.py')
        runner=importlib.util.module_from_spec(spec);spec.loader.exec_module(runner)
        case=runner.load_suite(ROOT/'benchmarks/pedagogy_cases.json')['cases'][0]
        class Fixture(Model):
            last_finish_reason='stop'
            def extract_structured(self, system, user, schema):
                self.extractions.append(json.loads(user))
                payload=json.loads(user)
                if 'allowed_actions' in payload:
                    return json.dumps({'action':'course_explain'})
                return json.dumps({'result':'correct','feedback':'Hi there! подходит для приветствия.','evidence':'Hi there!'})
        m=Fixture()
        trace=runner.TraceModel(m);events=[]
        def factory(args,storage,profile,config):
            return Tutor(storage,profile,trace,None,self.knowledge,Memory(storage,trace),curriculum=self.curr,play=False,board_enabled=True,adaptive=True,orchestrator=True,pedagogy=True)
        with redirect_stdout(StringIO()):
            session=DesktopSession(self.db,events.append,factory)
            result=runner.run_dialog(case,session,events)
        self.assertEqual(len(result['turns']),len(case['steps']),result['turns'][-1])
        self.assertTrue(all(c['pass'] for c in result['checks']),[c for c in result['checks'] if not c['pass']])
        self.assertEqual(session.tutor.lesson.completed(),{'en.greetings','en.introductions'})
        self.assertEqual(len(m.extractions),3)
        self.assertEqual(len(m.calls),0)
        lessons=[t for t in result['turns'] if t['input'].get('direct_lesson')]
        self.assertEqual(len(lessons),2)
        self.assertTrue(all(t['metrics']['direct_lesson'] for t in lessons))
