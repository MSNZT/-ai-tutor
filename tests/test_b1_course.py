"""B1 authored text bank, end-to-end desktop and SQLite (MLX/FSRS doubles)."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from ai_tutor.memory.storage import Storage
from ai_tutor.memory.vocabulary import PersonalVocabulary
from ai_tutor.tutor.curriculum import Curriculum
from ai_tutor.tutor.knowledge import KnowledgeBase
from ai_tutor.tutor.lesson import LessonEngine
from ai_tutor.tutor.exercise import grade_fixed
from test_conversation_practice import Model
from test_repetition import Scheduler, Card, Rating
import test_a1_course as helpers

ROOT=Path(__file__).resolve().parents[1]
AUDIO={'en.b1.t16','en.b1.t17'}

class B1CourseTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.curr=Curriculum(ROOT/'resources/curriculum',ROOT/'resources/knowledge')
        cls.knowledge=KnowledgeBase(ROOT/'resources/knowledge')
        cls.bank=json.loads((ROOT/'resources/pedagogy/en_b1_v1.json').read_text())['blocks']
        cls.lex=json.loads((ROOT/'resources/pedagogy/en_b1_vocabulary_v1.json').read_text())['blocks']
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);self.path=Path(tmp.name)/'db'
        self.db=Storage(self.path);self.addCleanup(self.db.close)
        self.p=self.db.get_or_create_profile('English','en','B1');self.model=Model();self.events=[]
        mock=patch('ai_tutor.memory.repetition.load_fsrs',side_effect=lambda:(Scheduler(),Card,Rating));mock.start();self.addCleanup(mock.stop)
    factory=helpers.A1CourseTests.factory
    open=helpers.A1CourseTests.open
    send=helpers.A1CourseTests.send
    submit=helpers.A1CourseTests.submit
    def seed_prior(self,bid):
        ids=[]
        for b in self.curr.blocks('en','B1'):
            if b.id==bid:break
            if b.id not in AUDIO:ids.append(b.id)
        with self.db.conn:
            self.db.conn.executemany("insert into lesson_progress(profile_id,block_id,phase,evidence) values(?,?,'completed','test fixture')",[(self.p['id'],x) for x in ids])
    def test_bank_coverage(self):
        blocks=self.curr.blocks('en','B1')
        self.assertEqual({b.id for b in blocks if b.kind in ('listening','pronunciation')},AUDIO)
        self.assertEqual(list(self.bank),[b.id for b in blocks if b.id not in AUDIO]);self.assertEqual(set(self.lex),set(self.bank))
        self.assertEqual(len(self.bank),44);self.assertEqual(sum(map(len,self.bank.values())),64)
        self.assertEqual(sum(len(g['tasks']) for gs in self.bank.values() for g in gs),256)
        self.assertEqual(sum(len(b['entries']) for b in self.lex.values()),40)
        self.assertEqual(sum(len(b['tasks']) for b in self.lex.values()),80)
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
            for e in self.lex[bid]['entries']:
                self.assertIn(e['text'].casefold(), ' '.join(g['explanation'] for g in goals if not g.get('lexical_focus')).casefold())
    def test_full_b1_desktop(self):
        s=self.open();self.assertEqual(s.state()['lesson']['current']['id'],'en.b1.g01')
        self.assertEqual(s.state()['lesson']['levels']['A0']['placement_skipped'],18)
        self.assertEqual(s.state()['lesson']['levels']['A1']['placement_skipped'],42)
        self.assertEqual(s.state()['lesson']['levels']['A2']['placement_skipped'],42)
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
        self.assertEqual(count,192)
        self.assertEqual(st['lesson']['levels']['B1']['completed'],44);self.assertEqual(st['lesson']['levels']['B1']['audio_deferred'],2)
        self.assertEqual(set(st['lesson']['audio_deferred']),AUDIO|{'en.b2.t19','en.b2.t20','en.b2.t21'}|{'en.c1.t19','en.c1.t20','en.c1.t21'});self.assertEqual(st['lesson']['current']['level'],'B2')
        self.assertEqual(s.tutor.lesson.completed(),set(self.bank))
        self.assertEqual(self.model.structured,[]);self.assertEqual(self.model.calls,[])
        expected={(e['text'],e['translation']) for block in self.lex.values() for e in block['entries']}
        vocab=PersonalVocabulary(self.db,self.p['id']).list(limit=500);self.assertEqual({(v['text'],v['translation']) for v in vocab},expected)
        self.assertTrue(all(v['level']=='B1' for v in vocab));self.assertGreater(st['vocabulary']['production']['correct'],0)
        reopened=Storage(self.path)
        try:self.assertEqual(self.open(reopened).state()['lesson'],st['lesson'])
        finally:reopened.close()
        self.assertEqual(LessonEngine(self.db,self.p,self.curr).current().id,'en.b1.t16')
    def test_daily_interview(self):
        self.seed_prior('en.b1.t01');s=self.open(daily=True)
        self.assertEqual(s.state()['daily']['block_id'],'en.b1.t01')
        self.assertTrue(s.state()['history'][0]['content'].startswith('Начнём урок'))
        for _ in range(3*len(self.bank['en.b1.t01'])):
            self.send(s,action='exercise');st,result=self.submit(s);self.assertEqual(result['result'],'correct')
        self.assertEqual(st['daily']['phase'],'dialogue');self.assertEqual(st['conversation_practice']['scenario'],'b1_interview')
        for a in ('I’ve been working in IT for two years.','I’m good at solving problems.','I applied for this job because I want to develop my communication skills.'):
            st=self.send(s,action='chat',text=a)
        self.assertEqual(st['daily']['phase'],'finished');self.assertEqual(st['daily']['dialogue'],'completed');self.assertEqual(self.model.structured,[])
    def test_writing_semantic_alternative_and_hint(self):
        self.seed_prior('en.b1.t19');s=self.open();engine=s.tutor.exercises
        for _ in range(len(self.bank['en.b1.t19'])):
            self.send(s,action='exercise');self.submit(s)
        st=self.send(s,action='exercise');self.assertIn('рабочее письмо',st['board']['exercise']['prompt'])
        alternative='Hi Sam, I have another appointment on Monday. Could we move our meeting to Wednesday at 10? Please confirm. Best, Alex.'
        self.model.next={'result':'correct','feedback':'Все требования выполнены.','evidence':alternative}
        st,result=self.submit(s,alternative)
        self.assertEqual((result['result'],result['method']),('correct','llm'));self.assertEqual(len(self.model.structured),1)
        self.send(s,action='exercise');st,result=self.submit(s,hint=True)
        self.assertEqual(result['result'],'correct');self.assertFalse(engine.pedagogy.status('en.b1.t19','check')['objectives'][0]['ready'])
