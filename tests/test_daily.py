"""Daily plan tests through the native desktop transport (no MLX)."""
import json
from datetime import date,timedelta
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
from test_conversation_practice import Model
from test_repetition import Scheduler, Card, Rating

ROOT=Path(__file__).resolve().parents[1]
class DailyTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.curr=Curriculum(ROOT/'resources/curriculum',ROOT/'resources/knowledge')
        cls.knowledge=KnowledgeBase(ROOT/'resources/knowledge')
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);self.path=Path(tmp.name)/'db'
        self.db=Storage(self.path);self.addCleanup(self.db.close)
        self.p=self.db.get_or_create_profile('English','en','A0');self.v=PersonalVocabulary(self.db,self.p['id']);self.model=Model();self.events=[]
        mock=patch('ai_tutor.memory.repetition.load_fsrs',side_effect=lambda:(Scheduler(),Card,Rating));mock.start();self.addCleanup(mock.stop)
    def factory(self,args,storage,profile,config):
        return Tutor(storage,profile,self.model,None,self.knowledge,Memory(storage,self.model),curriculum=self.curr,
                     play=False,board_enabled=True,adaptive=True,orchestrator=True,pedagogy=True)
    def open(self,storage=None,name='English',daily=True):
        s=DesktopSession(storage or self.db,self.events.append,self.factory,initiative=True,daily=daily)
        self.send(s,action='open',name=name);return s
    def send(self,s,**request):
        with redirect_stdout(StringIO()):return s.handle(request)
    def due(self,count):
        for i in range(count):
            v=self.v.add(f'word {i}',translation=f'слово {i}')
            self.v.observe(v['id'],'recognition','incorrect','ошибка')
        with self.db.conn:
            self.db.conn.execute("update vocabulary_observations set created_at='2020-01-02 00:00:00'")
            self.db.conn.execute("update personal_vocabulary set created_at='2020-01-01 00:00:00'")
    def answer(self,s,*,value=None,action='answer'):
        item=s.state()['board']['exercise'];self.assertIsNotNone(item)
        ex=json.loads(s.tutor.exercises._row(item['id'])['payload'])
        if value is None:value=str(item['options'].index(ex['answers'][0])+1) if item['kind']=='choice' else ex['answers'][0]
        return self.send(s,action=action,conversation_id=s.tutor.conversation_id,exercise_id=item['id'],value=value)
    def test_fresh_profile_starts_lesson_without_new_card_backlog(self):
        s=self.open();state=s.state();self.assertEqual(state['daily']['phase'],'lesson');self.assertEqual(state['daily']['reviews']['planned'],0)
        self.assertEqual(state['reviews']['new_due'],20);self.assertEqual(state['history'][0]['role'],'assistant');self.assertIn('Приветствия',state['history'][-1]['content'])
        self.assertIsNone(state['board']['exercise']);self.assertIsNotNone(state['board']['course_offer']);self.assertFalse(self.model.structured)
        self.assertEqual(len(state['history']),1);self.assertTrue(state['history'][0]['content'].startswith('Начнём урок'))
        self.assertNotIn('запланированных повторений',state['history'][0]['content'])
        self.assertEqual(s.daily._row()['announced'],1)
        self.assertEqual(len(self.open().state()['history']),1)
    def test_bounded_review_and_progress_after_restart(self):
        self.due(7);s=self.open();st=s.state();self.assertEqual(st['daily']['reviews']['planned'],5);self.assertEqual(st['daily']['phase'],'review')
        self.assertIn('Сегодня начнём с повторения: 5 карточек.',st['history'][0]['content']);self.assertEqual(st['board']['exercise']['block_id'],'review.vocabulary');self.assertEqual(st['vocabulary']['saved'],7)
        st=self.answer(s);self.assertEqual(st['daily']['reviews']['answered'],1);self.assertEqual(st['daily']['reviews']['independent_correct'],1)
        pending=st['board']['exercise']['id'];n=len(st['history']);other=Storage(self.path)
        try:
            s=self.open(other);self.assertEqual(s.state()['board']['exercise']['id'],pending);self.assertEqual(len(s.state()['history']),n)
            for i in range(4):st=self.answer(s)
            self.assertEqual(st['daily']['phase'],'lesson');self.assertEqual(st['daily']['reviews']['answered'],5)
            self.assertEqual(st['reviews']['review_due'],2);self.assertIsNone(st['board']['exercise']);self.assertIn('Начнём урок',st['history'][-1]['content'])
        finally:other.close()
    def test_hint_and_cancel_defer_without_false_mastery(self):
        self.due(3);s=self.open();self.answer(s,action='hint');st=self.answer(s)
        self.assertEqual(st['daily']['reviews']['answered'],1);self.assertEqual(st['daily']['reviews']['independent_correct'],0)
        st=self.answer(s,action='cancel');self.assertEqual(st['daily']['phase'],'lesson');self.assertEqual(st['daily']['reviews']['deferred'],2)
        self.assertIsNone(st['board']['exercise']);self.assertEqual(st['daily']['reviews']['remaining'],0)
        self.assertEqual(self.db.conn.execute("select count(*) from exercises where state='cancelled'").fetchone()[0],1)
    def test_incorrect_review_not_repeated_in_same_plan(self):
        self.due(1);s=self.open();self.model.next={'result':'incorrect','feedback':'Нет.','evidence':'не знаю'}
        st=self.answer(s,value='не знаю');self.assertEqual(st['daily']['reviews']['answered'],1);self.assertEqual(st['daily']['reviews']['independent_correct'],0);self.assertEqual(st['daily']['phase'],'lesson')
        self.send(s,action='resume');self.assertIsNone(s.state()['board']['exercise'])
    def test_full_lesson_dialogue_and_summary(self):
        s=self.open()
        for _ in range(12):
            self.send(s,action='exercise');st=self.answer(s)
        self.assertTrue(st['daily']['course_completed']);self.assertEqual(st['daily']['phase'],'dialogue');self.assertEqual(st['conversation_practice']['scenario'],'meet_friend')
        self.assertEqual(st['lesson']['current']['id'],'en.introductions');self.assertEqual(st['history'][-1]['role'],'assistant');self.assertNotIn('',[x['content'] for x in st['history']])
        for a in ['Hi!','Thanks!','Bye!']:st=self.send(s,action='chat',text=a)
        self.assertEqual(st['daily']['phase'],'finished');self.assertEqual(st['daily']['dialogue'],'completed');self.assertIn('План занятия завершён',st['history'][-1]['content'])
        count=len(st['history']);self.send(s,action='resume');self.assertEqual(len(s.state()['history']),count)
        self.assertEqual(self.model.structured,[]);self.assertEqual(self.model.calls,[])
    def test_pending_free_pause_and_profile_isolation(self):
        self.due(2);s=self.open();pending=s.state()['board']['exercise']['id'];self.send(s,action='mode',mode='free');self.assertNotIn('daily',s.state());self.assertIsNone(s.state()['board']['exercise'])
        self.send(s,action='pause');self.send(s,action='mode',mode='study');self.assertEqual(s.state()['board']['exercise']['id'],pending)
        self.send(s,action='resume');self.assertEqual(s.state()['board']['exercise']['id'],pending)
        other=self.open(name='Other');self.assertEqual(other.state()['daily']['reviews']['planned'],0)
        es=self.db.get_or_create_profile('Spanish','es','A0');self.assertNotIn('daily',self.open(name='Spanish').state())
    def test_new_day_resumes_old_pending_first(self):
        self.due(2);s=self.open();old=s.daily.today();pending=s.state()['board']['exercise']['id'];s.daily.today=lambda:old+timedelta(days=1)
        self.send(s,action='resume');self.assertEqual(s.state()['board']['exercise']['id'],pending);self.assertIsNone(s.state()['daily'])
        st=self.answer(s);self.assertEqual(st['daily']['day'],(old+timedelta(days=1)).isoformat());self.assertEqual(st['daily']['reviews']['planned'],1)
    def test_disabled_daily_and_v7_migration(self):
        s=self.open(daily=False);self.assertNotIn('daily',s.state());self.assertIn('Начнём урок',s.state()['history'][0]['content'])
        with self.db.conn:
            self.db.conn.execute('drop table daily_sessions');self.db.conn.execute('pragma user_version=7')
        restored=Storage(self.path)
        try:
            self.assertEqual(restored.conn.execute('pragma user_version').fetchone()[0],10)
            self.assertEqual(restored.count_turns(s.tutor.conversation_id),1)
            self.assertEqual(self.open(restored).state()['daily']['phase'],'lesson')
        finally:restored.close()
