"""Authored A1 bank and integration; no real MLX inference or audio."""
import json
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from ai_tutor.desktop import DesktopSession
from ai_tutor.memory.storage import Storage
from ai_tutor.memory.vocabulary import PersonalVocabulary
from ai_tutor.memory.extraction import Memory
from ai_tutor.tutor.curriculum import Curriculum
from ai_tutor.tutor.knowledge import KnowledgeBase
from ai_tutor.tutor.engine import Tutor
from ai_tutor.tutor.lesson import LessonEngine
from ai_tutor.tutor.exercise import ExerciseEngine, grade_fixed
from test_conversation_practice import Model
from test_repetition import Scheduler, Card, Rating

ROOT=Path(__file__).resolve().parents[1]
AUDIO={'en.a1.t07','en.a1.t08'}

class A1CourseTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.curr=Curriculum(ROOT/'resources/curriculum',ROOT/'resources/knowledge')
        cls.knowledge=KnowledgeBase(ROOT/'resources/knowledge')
        cls.bank=json.loads((ROOT/'resources/pedagogy/en_a1_v1.json').read_text())['blocks']
        cls.lex=json.loads((ROOT/'resources/pedagogy/en_a1_vocabulary_v1.json').read_text())['blocks']
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);self.path=Path(tmp.name)/'db'
        self.db=Storage(self.path);self.addCleanup(self.db.close)
        self.p=self.db.get_or_create_profile('English','en','A1');self.model=Model();self.events=[]
        mock=patch('ai_tutor.memory.repetition.load_fsrs',side_effect=lambda:(Scheduler(),Card,Rating));mock.start();self.addCleanup(mock.stop)
    def factory(self,args,storage,profile,config):
        return Tutor(storage,profile,self.model,None,self.knowledge,Memory(storage,self.model),curriculum=self.curr,
                     play=False,board_enabled=True,adaptive=True,orchestrator=True,pedagogy=True)
    def open(self,storage=None,daily=False):
        s=DesktopSession(storage or self.db,self.events.append,self.factory,initiative=True,daily=daily)
        self.send(s,action='open',name='English');return s
    def send(self,s,**request):
        with redirect_stdout(StringIO()):return s.handle(request)
    def submit(self,s, value=None, hint=False):
        item=s.state()['board']['exercise'];self.assertIsNotNone(item)
        ex=json.loads(s.tutor.exercises._row(item['id'])['payload'])
        args={'conversation_id':s.tutor.conversation_id,'exercise_id':item['id']}
        if hint:self.send(s,action='hint',**args)
        if value is None:value=str(item['options'].index(ex['answers'][0])+1) if item['kind']=='choice' else ex['answers'][0]
        state=self.send(s,action='answer',value=value,**args)
        result=next(event['data'] for event in reversed(self.events) if event['event']=='result')
        return state,result
    def seed_prior(self,bid):
        ids=[]
        for b in self.curr.blocks('en','A1'):
            if b.id==bid:break
            if b.id not in AUDIO:ids.append(b.id)
        with self.db.conn:
            self.db.conn.executemany("insert into lesson_progress(profile_id,block_id,phase,evidence) values(?,?,'completed','test fixture')",[(self.p['id'],x) for x in ids])
    def test_complete_bank_coverage(self):
        blocks=self.curr.blocks('en','A1')
        self.assertEqual({b.id for b in blocks if b.kind in ('listening','pronunciation')},AUDIO)
        self.assertEqual(list(self.bank),[b.id for b in blocks if b.id not in AUDIO]);self.assertEqual(set(self.lex),set(self.bank))
        self.assertEqual(len(self.bank),40);self.assertEqual(sum(map(len,self.bank.values())),74)
        self.assertEqual(sum(len(g['tasks']) for gs in self.bank.values() for g in gs),296)
        for bid,goals in self.bank.items():
            seen=set()
            for goal in goals:
                self.assertEqual([t['phase'] for t in goal['tasks']],['practice','practice','check','check'])
                for t in goal['tasks']:
                    ex=t['exercise'];self.assertNotIn(ex['prompt'],seen);seen.add(ex['prompt'])
                    self.assertRegex(ex['prompt'],r'[А-Яа-яЁё]')
                    if ex['kind']=='choice':
                        self.assertEqual(len(ex['answers']),1)
                        for i,o in enumerate(ex['options'],1):self.assertEqual(grade_fixed(ex,str(i)),o==ex['answers'][0])
    def test_full_a1_text_course_through_desktop(self):
        s=self.open();self.assertEqual(s.state()['lesson']['current']['id'],'en.a1.g01')
        self.assertEqual(s.state()['lesson']['levels']['A0']['completed'],0)
        self.assertEqual(s.state()['lesson']['levels']['A0']['placement_skipped'],18)
        count=0
        for bid,goals in self.bank.items():
            with self.subTest(block=bid):
                self.assertEqual(s.state()['lesson']['current']['id'],bid)
                self.assertIn(s.tutor.lesson.current().title,s.state()['history'][-1]['content'])
                for phase,n in [('practice',len(goals)),('check',2*len(goals))]:
                    for _ in range(n):
                        st=self.send(s,action='exercise');item=st['board']['exercise'];self.assertEqual(item['phase'],phase)
                        self.assertNotIn('answers',item);self.assertNotIn('pedagogy',item)
                        st,result=self.submit(s);self.assertEqual((result['result'],result['method']),('correct','exact'));count+=1
                self.assertIn(bid,s.tutor.lesson.completed())
        self.assertEqual(count,222)
        self.assertEqual(st['lesson']['levels']['A1']['completed'],40);self.assertEqual(st['lesson']['levels']['A1']['audio_deferred'],2)
        self.assertEqual(set(st['lesson']['audio_deferred']),AUDIO|{'en.a2.t16','en.a2.t17','en.b1.t16','en.b1.t17'}|{'en.b2.t19','en.b2.t20','en.b2.t21'}|{'en.c1.t19','en.c1.t20','en.c1.t21'});self.assertEqual(st['lesson']['current']['level'],'A2')
        self.assertEqual(s.tutor.lesson.completed(),set(self.bank))
        self.assertEqual(self.model.structured,[]);self.assertEqual(self.model.calls,[])
        expected={(e['text'],e['translation']) for block in self.lex.values() for e in block['entries']}
        vocab=PersonalVocabulary(self.db,self.p['id']).list(limit=500);self.assertEqual({(v['text'],v['translation']) for v in vocab},expected)
        self.assertTrue(all(v['level']=='A1' for v in vocab));self.assertGreater(st['vocabulary']['production']['correct'],0)
        reopened=Storage(self.path)
        try:self.assertEqual(self.open(reopened).state()['lesson'],st['lesson'])
        finally:reopened.close()
        self.assertEqual(LessonEngine(self.db,self.p,self.curr).current().id,'en.a1.t07')
    def test_a1_lexical_evidence_and_unlisted_synonym(self):
        self.seed_prior('en.a1.t01');s=self.open();engine=s.tutor.exercises
        goals=engine.pedagogy.blocks['en.a1.t01'];self.assertTrue(goals[-1]['lexical_focus'])
        # Pass practice for every objective and the two earlier check goals.
        for _ in range(len(goals)+2*(len(goals)-1)):
            self.send(s,action='exercise');self.submit(s)
        st=self.send(s,action='exercise');item=st['board']['exercise'];private=json.loads(engine._row(item['id'])['payload']);self.assertTrue(private['pedagogy']['lexical_focus'])
        self.model.next={'result':'correct','feedback':'Допустимый перевод.','evidence':'writing table'}
        st,result=self.submit(s,'writing table');self.assertEqual(result['result'],'ungraded');self.assertNotIn('vocabulary_observation',result)
        self.assertFalse(engine.pedagogy.status('en.a1.t01','check')['objectives'][-1]['ready'])
        self.send(s,action='exercise');st,result=self.submit(s,hint=True);self.assertEqual(result['vocabulary_observation']['result'],'partial')
        self.assertFalse(engine.pedagogy.status('en.a1.t01','check')['objectives'][-1]['ready'])
    def test_a1_dialogue_daily_flow(self):
        self.seed_prior('en.a1.t02');s=self.open(daily=True)
        self.assertEqual(s.state()['daily']['block_id'],'en.a1.t02')
        for _ in range(3*len(self.bank['en.a1.t02'])):
            self.send(s,action='exercise');st,result=self.submit(s);self.assertEqual(result['result'],'correct')
        self.assertEqual(st['daily']['phase'],'dialogue');self.assertEqual(st['conversation_practice']['scenario'],'a1_clothes')
        for a in ('Do you have this in a smaller size?','Can I try it on?','This shirt is cheaper than that one.'):
            st=self.send(s,action='chat',text=a)
        self.assertEqual(st['daily']['phase'],'finished');self.assertEqual(st['daily']['dialogue'],'completed');self.assertIsNone(st['conversation_practice'])
        self.assertEqual(self.model.structured,[])
