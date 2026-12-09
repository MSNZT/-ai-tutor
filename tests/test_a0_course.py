"""A0 authored-bank regression: real desktop transport, real SQLite, no MLX."""
import json
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from ai_tutor.desktop import DesktopSession
from ai_tutor.memory.storage import Storage
from ai_tutor.memory.extraction import Memory
from ai_tutor.tutor.curriculum import Curriculum
from ai_tutor.tutor.knowledge import KnowledgeBase
from ai_tutor.tutor.engine import Tutor
from ai_tutor.tutor.lesson import LessonEngine
from ai_tutor.tutor.exercise import ExerciseEngine, grade_fixed
from test_exercise import Model

ROOT=Path(__file__).resolve().parents[1]
AUDIO={'en.a0.t01','en.a0.t02','en.a0.t04'}
ALL_DEFERRED=AUDIO|{'en.a1.t07','en.a1.t08','en.a2.t16','en.a2.t17','en.b1.t16','en.b1.t17'}|{'en.b2.t19','en.b2.t20','en.b2.t21'}|{'en.c1.t19','en.c1.t20','en.c1.t21'}

class A0CourseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.curr=Curriculum(ROOT/'resources/curriculum',ROOT/'resources/knowledge')
        cls.k=KnowledgeBase(ROOT/'resources/knowledge')
        cls.bank=json.loads((ROOT/'resources/pedagogy/en_a0_v1.json').read_text())['blocks']

    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'tutor.db';self.db=Storage(self.path);self.addCleanup(self.db.close)
        self.p=self.db.get_or_create_profile('English','en','A0');self.model=Model();self.events=[]

    def factory(self,args,storage,profile,config):
        return Tutor(storage,profile,self.model,None,self.k,Memory(storage,self.model),curriculum=self.curr,
                     play=False,board_enabled=True,adaptive=True,orchestrator=True,pedagogy=True)

    def session(self,db):
        sess=DesktopSession(db,self.events.append,self.factory);sess.handle({'action':'open','name':'English'});return sess

    def test_exact_bank_coverage_and_no_duplicate_prompts(self):
        blocks=self.curr.blocks('en','A0');self.assertEqual({b.id for b in blocks if b.kind in ('pronunciation','listening')},AUDIO)
        self.assertEqual(list(self.bank),[b.id for b in blocks if b.id not in AUDIO])
        self.assertEqual(sum(len(x) for x in self.bank.values()),34)
        self.assertEqual(sum(len(g['tasks']) for x in self.bank.values() for g in x),136)
        for block,goals in self.bank.items():
            with self.subTest(block=block):
                seen=set()
                for g in goals:
                    self.assertEqual([t['phase'] for t in g['tasks']],['practice','practice','check','check'])
                    for t in g['tasks']:
                        ex=t['exercise'];self.assertNotIn(ex['prompt'],seen);seen.add(ex['prompt'])
                        self.assertRegex(ex['prompt'],r'[А-Яа-яЁё]')
                        if ex['kind']=='choice':
                            self.assertEqual(len(ex['answers']),1)
                            for index,option in enumerate(ex['options'],1):
                                self.assertEqual(grade_fixed(ex,str(index)),option==ex['answers'][0])
                        else:self.assertFalse(ex['options'])

    def test_full_text_course_through_desktop(self):
        class CourseRouter(Model):
            last_finish_reason='stop'
            def extract_structured(self, system, user, schema):
                payload=json.loads(user)
                if 'allowed_actions' not in payload:
                    raise AssertionError('Unexpected model generation during authored course')
                self.extractions.append(payload)
                return json.dumps({'action':'course_explain'})
        self.model=CourseRouter()
        with redirect_stdout(StringIO()):
            s=self.session(self.db);e=s.tutor.exercises
            count=0;blocks=[]
            for block,goals in self.bank.items():
                self.assertEqual(s.state()['lesson']['current']['id'],block)
                blocks.append(block)
                # Course material is available without asking the model to invent it.
                state=s.handle({'action':'chat','text':'Начнём текущий урок.'})
                self.assertTrue(state['metrics']['direct_lesson'])
                explanation=state['history'][-1]['content']
                for g in goals:self.assertIn(g['explanation'],explanation)
                before_calls=len(self.model.extractions)
                for phase,n in [('practice',len(goals)),('check',2*len(goals))]:
                    for _ in range(n):
                        st=s.handle({'action':'exercise'});pending=st['board']['exercise']
                        self.assertEqual(pending['phase'],phase)
                        self.assertNotIn('answers',pending);self.assertNotIn('pedagogy',pending)
                        private=json.loads(e._row(pending['id'])['payload'])
                        value=str(pending['options'].index(private['answers'][0])+1) if phase=='practice' else private['answers'][0]
                        s.handle({'action':'answer','conversation_id':s.tutor.conversation_id,'exercise_id':pending['id'],'value':value})
                        result=next(event['data'] for event in reversed(self.events) if event['event']=='result')
                        self.assertEqual((result['result'],result['method']),('correct','exact'))
                        self.assertIsNone(e.pending());count+=1
                self.assertIn(block,s.tutor.lesson.completed())
                self.assertEqual(len(self.model.extractions),before_calls)
            self.assertEqual(count,102)
            status=s.state()['lesson']
            self.assertEqual(status['current']['id'],'en.a1.g01')
            self.assertEqual(status['levels']['A0']['completed'],15)
            self.assertEqual(status['levels']['A0']['total'],18)
            self.assertEqual(status['levels']['A0']['audio_deferred'],3)
            self.assertEqual(set(status['audio_deferred']),ALL_DEFERRED)
            self.assertEqual(s.tutor.lesson.completed(),set(blocks))
            self.assertEqual({row['id'] for row in s.tutor.lesson.map() if row['status']=='audio_deferred'},ALL_DEFERRED)
            self.assertEqual(len(self.model.extractions),15);self.assertEqual(self.model.calls,[])
            self.assertEqual(self.db.conn.execute("select count(*) from lesson_progress where phase='completed'").fetchone()[0],15)
            # Disabling text deferral exposes the earliest unassessed audio unit again.
            self.assertEqual(LessonEngine(self.db,self.p,self.curr).current().id,'en.a0.t01')
            reopened=Storage(self.path)
            try:
                s2=self.session(reopened)
                self.assertEqual(s2.state()['lesson'],status)
                self.assertEqual(s2.tutor.lesson.completed(),set(blocks))
            finally:reopened.close()

    def test_new_block_error_hint_and_restart(self):
        with self.db.conn:
            self.db.conn.executemany("insert into lesson_progress(profile_id,block_id,phase,evidence) values(?,?,'completed','existing evidence')",[(self.p['id'],b) for b in ('en.greetings','en.introductions')])
        e=ExerciseEngine(LessonEngine(self.db,self.p,self.curr),self.model,self.k,adaptive=True,pedagogy=True)
        first=e.create();self.assertEqual(first['block_id'],'en.numbers')
        raw=json.loads(e._row(first['id'])['payload']);wrong=next(i for i,v in enumerate(first['options'],1) if v!=raw['answers'][0]);e.submit(first['id'],str(wrong))
        second=e.create();self.assertNotEqual(first['prompt'],second['prompt']);e.hint(second['id'])
        raw=json.loads(e._row(second['id'])['payload']);e.submit(second['id'],str(second['options'].index(raw['answers'][0])+1))
        self.assertFalse(e.pedagogy.status('en.numbers','practice')['objectives'][0]['ready'])
        third=e.create();reopened=Storage(self.path)
        try:
            r=ExerciseEngine(LessonEngine(reopened,self.p,self.curr),self.model,self.k,adaptive=True,pedagogy=True)
            self.assertEqual(r.pending(),third);raw=json.loads(r._row(third['id'])['payload']);r.submit(third['id'],str(third['options'].index(raw['answers'][0])+1))
            self.assertTrue(r.pedagogy.status('en.numbers','practice')['objectives'][0]['ready'])
            self.assertFalse(r.pedagogy.status('en.numbers','practice')['ready'])
        finally:reopened.close()

    def test_numeric_choice_is_graded_by_selected_index_not_reference_text(self):
        e=ExerciseEngine(LessonEngine(self.db,self.p,self.curr),self.model,self.k,adaptive=True,pedagogy=True)
        # The desktop sends a one-based option index. A number in an answer key
        # must never override selection-based grading.
        ex=e.pedagogy.next_task('en.greetings','practice')
        ex.update(options=['2','9','7'],answers=['2'],prompt='Какое число означает two?')
        initial=e.lesson.status()['current']
        item=e._persist_course(ex,initial,initial|{'phase':'practice'})
        self.assertEqual(e.submit(item['id'],'2')['result'],'incorrect')
        self.assertFalse(e.pedagogy.status('en.greetings','practice')['objectives'][0]['ready'])

    def test_deferral_not_mistaken_for_placement_or_audio_completion(self):
        plain=LessonEngine(self.db,self.p,self.curr)
        self.assertEqual(plain.audio_deferred(),set())
        text=LessonEngine(self.db,self.p,self.curr,defer_audio=True)
        self.assertEqual(text.audio_deferred(),ALL_DEFERRED);self.assertEqual(text.placement_skipped(),set());self.assertEqual(text.completed(),set())
        with self.assertRaises(ValueError):text.advance('en.a0.t01','check',evidence='text')
        p=self.db.get_or_create_profile('Other','en','B1')
        high=LessonEngine(self.db,p,self.curr,defer_audio=True)
        self.assertEqual(high.audio_deferred(),{'en.b1.t16','en.b1.t17'}|{'en.b2.t19','en.b2.t20','en.b2.t21'}|{'en.c1.t19','en.c1.t20','en.c1.t21'});self.assertTrue(AUDIO<=high.placement_skipped());self.assertEqual(high.completed(),set())
        p=self.db.get_or_create_profile('Spanish','es','A0');self.assertEqual(LessonEngine(self.db,p,self.curr,defer_audio=True).audio_deferred(),set())

    def test_desktop_passes_selected_model_to_factory(self):
        got=[]
        def factory(args,storage,profile,config):
            got.append((args.model,config.model));return self.factory(args,storage,profile,config)
        for model in ('gemma-12b-q4','qwen35-9b-q6'):
            with patch.dict('os.environ',{'AI_TUTOR_MODEL':model}):
                DesktopSession(self.db,self.events.append,factory).handle({'action':'open','name':'English'})
        self.assertEqual(got,[('gemma-12b-q4','gemma-12b-q4'),('qwen35-9b-q6','qwen35-9b-q6')])
