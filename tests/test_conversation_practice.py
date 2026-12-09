"""End-to-end desktop contract; MLX semantics are exercised on Mac separately."""
import json
import sqlite3
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from ai_tutor.desktop import DesktopSession
from ai_tutor.memory.storage import Storage
from ai_tutor.memory.vocabulary import PersonalVocabulary
from ai_tutor.memory.extraction import Memory
from ai_tutor.tutor.curriculum import Curriculum
from ai_tutor.tutor.knowledge import KnowledgeBase
from ai_tutor.tutor.engine import Tutor
from test_lesson_session import FakeLLM
from test_repetition import Scheduler, Card, Rating

ROOT=Path(__file__).resolve().parents[1]
class Model(FakeLLM):
    def __init__(self):
        super().__init__();self.structured=[];self.next=None
    def extract_structured(self,system,user,schema):
        payload=json.loads(user);self.structured.append(payload)
        if 'allowed_actions' in payload:
            return json.dumps({'action': 'conversation_practice' if 'conversation_practice' in payload['allowed_actions'] and 'диалог' in payload['message'] else 'chat'})
        if self.next is None:raise AssertionError('Unexpected roleplay inference')
        value=self.next;self.next=None
        return value if isinstance(value,str) else json.dumps(value,ensure_ascii=False)

class DialogueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.curr=Curriculum(ROOT/'resources/curriculum',ROOT/'resources/knowledge')
        cls.knowledge=KnowledgeBase(ROOT/'resources/knowledge')
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);self.path=Path(tmp.name)/'db'
        self.db=Storage(self.path);self.addCleanup(self.db.close);self.p=self.db.get_or_create_profile('English','en','A0');self.model=Model();self.events=[]
        mock=patch('ai_tutor.memory.repetition.load_fsrs',side_effect=lambda:(Scheduler(),Card,Rating));mock.start();self.addCleanup(mock.stop)
    def factory(self,args,storage,profile,config):
        return Tutor(storage,profile,self.model,None,self.knowledge,Memory(storage,self.model),curriculum=self.curr,
                     play=False,board_enabled=True,adaptive=True,orchestrator=True,pedagogy=True)
    def open(self,storage=None,name='English'):
        s=DesktopSession(storage or self.db,self.events.append,self.factory,initiative=True)
        s.handle({'action':'open','name':name});return s
    def send(self,s,**request):
        with redirect_stdout(StringIO()):return s.handle(request)
    def chat(self,s,text):return self.send(s,action='chat',text=text)
    def start(self,s):return self.chat(s,'Давай разыграем диалог')
    def answer(self,s,answer=None):
        state=self.send(s,action='exercise');item=state['board']['exercise'];ex=json.loads(s.tutor.exercises._row(item['id'])['payload'])
        if answer is None:answer=str(item['options'].index(ex['answers'][0])+1) if item['kind']=='choice' else ex['answers'][0]
        return self.send(s,action='answer',conversation_id=s.tutor.conversation_id,exercise_id=item['id'],value=answer)
    def test_no_duplicate_vocabulary_but_saved(self):
        s=self.open();state=s.state();msg=state['history'][0]['content']
        self.assertNotIn('Лексика этого урока',msg);self.assertEqual(msg.count('Good morning!'),1)
        self.assertIn('разыграть короткий диалог',msg)
        self.assertEqual(state['vocabulary']['saved'],10);self.assertEqual(state['reviews']['new_due'],20)
    def test_roleplay_complete_no_learning_state_mutation(self):
        s=self.open();before=s.state();st=self.start(s)
        self.assertEqual(st['conversation_practice']['scenario'],'meet_friend');self.assertIn('Hey!',st['history'][-1]['content'])
        self.assertEqual(len(self.model.structured),1);self.assertIsNone(st['board']['course_offer'])
        for text,expected in [('Hi!','Here you go!'),('Thanks!','See you!'),('Bye!','3 из 3')]:
            st=self.chat(s,text);self.assertIn(expected,st['history'][-1]['content'])
        self.assertIsNone(st['conversation_practice']);self.assertEqual(st['lesson'],before['lesson']);self.assertEqual(st['vocabulary'],before['vocabulary']);self.assertEqual(st['reviews'],before['reviews']);self.assertEqual(len(self.model.structured),1)
        row=self.db.conn.execute('select * from conversation_practice').fetchone();self.assertEqual(row['state'],'completed');self.assertEqual([x['result'] for x in json.loads(row['results'])],['independent']*3)
        self.assertTrue(s.tutor.sync());self.assertEqual(self.model.extractions,[])
        self.assertNotIn('Hey!',str(self.db.load_history(s.tutor.conversation_id,for_model=True)))
        turn=self.db.conn.execute('select id from turns where practice_session_id is not null').fetchone()[0]
        with self.assertRaises(sqlite3.IntegrityError),self.db.conn:
            self.db.conn.execute('insert into profile_facts(profile_id,key,value,source_turn_id) values(?,?,?,?)',(self.p['id'],'name','Sam',turn))
    def test_help_retry_skip_and_novel_answer(self):
        s=self.open();self.start(s)
        self.model.next={'outcome':'help','feedback':'Это дружеское приветствие.'};st=self.chat(s,'Что это значит?');self.assertEqual(st['conversation_practice']['step'],1);self.assertTrue(st['conversation_practice']['assisted'])
        for _ in range(3):
            self.model.next={'outcome':'retry','feedback':'Попробуй ещё раз.'};st=self.chat(s,'Good night!');self.assertEqual(st['conversation_practice']['step'],1)
        self.assertIn('Hi!',st['history'][-1]['content']);st=self.chat(s,'Hi!');self.assertEqual(st['conversation_practice']['step'],2)
        self.model.next={'outcome':'correct','feedback':'Естественно!'};st=self.chat(s,'Cheers, mate!');self.assertEqual(st['conversation_practice']['step'],3)
        self.model.next={'outcome':'skip','feedback':''};st=self.chat(s,'Пропустим');self.assertIn('1 из 3',st['history'][-1]['content']);self.assertIsNone(st['conversation_practice'])
        r=json.loads(self.db.conn.execute('select results from conversation_practice').fetchone()[0]);self.assertEqual([x['result'] for x in r],['assisted','independent','not_demonstrated'])
    def test_invalid_model_output_preserves_state(self):
        s=self.open();self.start(s);self.model.next='broken';st=self.chat(s,'Hullo');self.assertEqual(st['conversation_practice']['step'],1);self.assertFalse(st['conversation_practice']['assisted']);self.assertIn('Не удалось',st['history'][-1]['content'])
    def test_topic_change_returns_to_normal_chat(self):
        s=self.open();self.start(s);self.model.next={'outcome':'other_topic','feedback':''};st=self.chat(s,'Почему I am agree неправильно?')
        self.assertEqual(st['history'][-1]['content'],'OK');self.assertIsNone(st['conversation_practice']);self.assertEqual(self.model.calls[-1][2],'[Input mode: text]\nПочему I am agree неправильно?')
        self.assertEqual(self.db.conn.execute('select state from conversation_practice').fetchone()[0],'stopped');self.assertIsNone(self.db.conn.execute('select practice_session_id from turns order by id desc limit 1').fetchone()[0])
    def test_restart_pause_and_free_mode(self):
        s=self.open();self.start(s);self.chat(s,'Hi!');cid=s.tutor.conversation_id
        self.send(s,action='mode',mode='free');self.assertIsNone(s.state()['conversation_practice'])
        self.send(s,action='mode',mode='study');self.assertEqual(s.state()['conversation_practice']['step'],2)
        self.send(s,action='pause');with_error=lambda:self.chat(s,'Thanks!')
        with self.assertRaises(ValueError):with_error()
        self.send(s,action='resume');reopened=Storage(self.path)
        try:
            s2=self.open(reopened);self.assertEqual(s2.tutor.conversation_id,cid);self.assertEqual(s2.state()['conversation_practice']['step'],2)
            with self.assertRaises(ValueError):self.send(s2,action='exercise')
            self.model.next={'outcome':'leave','feedback':''};self.assertIsNone(self.chat(s2,'Вернёмся к уроку')['conversation_practice'])
            self.assertIsNotNone(self.send(s2,action='exercise')['board']['exercise'])
        finally:reopened.close()
    def test_pending_and_profile_isolation(self):
        s=self.open();self.send(s,action='exercise');st=self.start(s);self.assertIsNone(st['conversation_practice']);self.assertIsNotNone(st['board']['exercise']);self.assertNotIn('conversation_practice',self.model.structured[-1]['allowed_actions'])
        self.db.get_or_create_profile('Other','en','A0');other=self.open(name='Other');self.start(other);self.assertIsNone(s.state()['conversation_practice']);self.assertIsNotNone(other.state()['conversation_practice'])
        self.db.get_or_create_profile('Spanish','es','A0');es=self.open(name='Spanish');self.assertIsNone(es.tutor.conversation_practice)
    def test_progress_unlocks_scenarios_and_reuses_weak_words(self):
        s=self.open();p=s.tutor.conversation_practice;self.assertEqual({x['id'] for x in p.eligible()},{'meet_friend','morning'})
        vocab=PersonalVocabulary(self.db,self.p['id']);v=next(x for x in vocab.list() if x['text']=='Good morning');vocab.observe(v['id'],'production','incorrect','Good night')
        self.assertEqual(self.start(s)['conversation_practice']['scenario'],'morning');self.model.next={'outcome':'leave','feedback':''};self.chat(s,'Остановимся')
        for _ in range(12):self.answer(s)
        self.assertEqual(s.state()['lesson']['current']['id'],'en.introductions');self.assertIn('new_colleague',{x['id'] for x in p.eligible()});self.assertEqual(self.start(s)['conversation_practice']['scenario'],'new_colleague')
    def test_migration_preserves_v6_history(self):
        cid=self.db.create_conversation(self.p['id']);self.db.save_turn(cid,'hello','hi')
        with self.db.conn:
            self.db.conn.execute('drop trigger validate_practice_turn')
            for table in ('profile_facts','learning_events'):
                for event in ('insert','update'):self.db.conn.execute(f'drop trigger no_roleplay_{table}_{event}')
            self.db.conn.execute('alter table turns drop column practice_session_id');self.db.conn.execute('drop table conversation_practice');self.db.conn.execute('pragma user_version=6')
        restored=Storage(self.path)
        try:
            self.assertEqual(restored.conn.execute('pragma user_version').fetchone()[0],10)
            self.assertEqual(restored.load_history(cid)[0]['content'],'[Input mode: text]\nhello');self.assertEqual(restored.conn.execute('select count(*) from conversation_practice').fetchone()[0],0)
        finally:restored.close()
