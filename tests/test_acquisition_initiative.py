"""Exercise/DB/desktop integration: no real model or microphone required."""
import json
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
from ai_tutor.memory.free_talk import recall
from ai_tutor.tutor.curriculum import Curriculum
from ai_tutor.tutor.knowledge import KnowledgeBase
from ai_tutor.tutor.engine import Tutor
from ai_tutor.tutor.context import build_context
from test_lesson_session import FakeLLM
from test_repetition import Scheduler, Card, Rating

ROOT=Path(__file__).resolve().parents[1]
class AcquisitionInitiativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.curr=Curriculum(ROOT/'resources/curriculum',ROOT/'resources/knowledge')
        cls.k=KnowledgeBase(ROOT/'resources/knowledge')
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'db';self.db=Storage(self.path);self.addCleanup(self.db.close)
        self.p=self.db.get_or_create_profile('English','en','A0');self.v=PersonalVocabulary(self.db,self.p['id']);self.model=FakeLLM();self.events=[]
        mock=patch('ai_tutor.memory.repetition.load_fsrs',side_effect=lambda:(Scheduler(),Card,Rating));mock.start();self.addCleanup(mock.stop)
    def factory(self,args,storage,profile,config):
        return Tutor(storage,profile,self.model,None,self.k,Memory(storage,self.model),curriculum=self.curr,
                     play=False,board_enabled=True,adaptive=True,orchestrator=True,pedagogy=True)
    def open(self,storage=None,profile='English',initiative=True):
        s=DesktopSession(storage or self.db,self.events.append,self.factory,initiative=initiative)
        s.handle({'action':'open','name':profile});return s
    def send(self,s,**request):
        with redirect_stdout(StringIO()):return s.handle(request)
    def item(self,word):
        return next(v for v in self.v.list(limit=500) if v['text']==word)
    def answer(self,s,answer=None):
        st=self.send(s,action='exercise');item=st['board']['exercise'];e=s.tutor.exercises
        ex=json.loads(e._row(item['id'])['payload'])
        if answer is None:answer=str(item['options'].index(ex['answers'][0])+1) if item['kind']=='choice' else ex['answers'][0]
        state=self.send(s,action='answer',conversation_id=s.tutor.conversation_id,exercise_id=item['id'],value=answer)
        result=next(event['data'] for event in reversed(self.events) if event['event']=='result')
        return state,result
    def test_open_is_assistant_first_and_persistent_no_model(self):
        s=self.open();st=s.state();self.assertEqual(len(st['history']),1);self.assertEqual(st['history'][0]['role'],'assistant')
        self.assertIn('Приветствия и вежливость',st['history'][0]['content']);self.assertIn('Готов к первому',st['history'][0]['content'])
        self.assertEqual(st['vocabulary']['saved'],10);self.assertEqual(st['reviews']['new_due'],20)
        self.assertEqual(st['vocabulary']['recognition']['unassessed'],10);self.assertEqual(st['vocabulary']['production']['unassessed'],10)
        self.assertEqual(self.model.extractions,[]);self.assertEqual(self.model.calls,[])
        self.assertEqual(self.db.conn.execute('select user_text from turns').fetchone()[0],'')
        self.assertEqual(st['board']['course_offer']['block_id'],'en.greetings')
        self.assertTrue(s.tutor.sync());self.assertEqual(self.model.extractions,[])
        history=self.db.load_history(s.tutor.conversation_id,for_model=True)
        self.assertEqual([x['role'] for x in history],['user','assistant']);self.assertIn('no student statement',history[0]['content'])
        n=len(self.events);reopened=Storage(self.path)
        try:
            again=self.open(reopened);self.assertEqual(again.state()['history'],st['history']);self.assertEqual(len(self.events),n)
            self.assertEqual(again.state()['vocabulary']['saved'],10)
        finally:reopened.close()
    def test_pending_exercise_suppresses_opening_and_stale_offer(self):
        s=self.open(initiative=False);item=self.send(s,action='exercise')['board']['exercise']
        reopened=Storage(self.path)
        try:
            s2=self.open(reopened);self.assertEqual(s2.state()['history'],[]);self.assertEqual(s2.state()['board']['exercise'],item)
            self.assertIsNone(s2.state()['board']['course_offer'])
        finally:reopened.close()
    def test_intro_offer_can_be_accepted_without_llm(self):
        s=self.open();o=s.state()['board']['course_offer'];st=self.send(s,action='accept_course_offer',conversation_id=o['conversation_id'],turn_index=o['turn_index'])
        self.assertEqual(st['board']['exercise']['block_id'],'en.greetings');self.assertIsNone(st['board']['course_offer']);self.assertEqual(self.model.extractions,[])
        with self.assertRaises(ValueError):self.send(s,action='accept_course_offer',conversation_id=o['conversation_id'],turn_index=o['turn_index'])
    def test_free_mode_new_and_pause(self):
        s=self.open();study=s.state()['history'];saved=self.v.stats()
        st=self.send(s,action='mode',mode='free');self.assertEqual(len(st['history']),1);self.assertIn('О чём сегодня',st['history'][0]['content']);self.assertNotIn('vocabulary',st)
        old=s.tutor.conversation_id;self.send(s,action='new');self.assertNotEqual(old,s.tutor.conversation_id)
        self.assertEqual(recall(self.db,self.p['id'],s.tutor.conversation_id,'привет'),[])
        self.send(s,action='pause');self.send(s,action='mode',mode='study');self.assertEqual(s.state()['history'],study)
        self.send(s,action='resume');self.assertEqual(s.state()['history'],study);self.assertEqual(self.v.stats(),saved)
    def test_two_lessons_produce_evidence_and_initiative_at_transition(self):
        s=self.open();state=None
        for i in range(12):
            state,result=self.answer(s)
            self.assertEqual(result['result'],'correct')
        self.assertEqual(state['lesson']['current']['id'],'en.introductions');self.assertEqual(state['lesson']['current']['phase'],'intro')
        self.assertEqual(len(state['history']),3);self.assertIn('Теперь проверим',state['history'][1]['content']);self.assertIn('Знакомство',state['history'][2]['content'])
        self.assertEqual(self.item('Hi')['learning_state'],'demonstrated');self.assertEqual(self.item('Hello')['learning_state'],'unassessed')
        self.assertGreater(state['vocabulary']['saved'],10);self.assertEqual(self.model.extractions,[])
        self.assertIn('Previously produced vocabulary',build_context(s.tutor,'продолжим',scope='course').reference)
        self.assertNotIn('Previously produced vocabulary',build_context(s.tutor,'поговорим о космосе').reference)
        self.assertIsNone(state['board']['exercise'])
    def test_hint_and_failed_choice_not_independent(self):
        s=self.open();item=self.send(s,action='exercise')['board']['exercise'];ex=json.loads(s.tutor.exercises._row(item['id'])['payload'])
        self.send(s,action='hint',conversation_id=s.tutor.conversation_id,exercise_id=item['id'])
        st=self.send(s,action='answer',conversation_id=s.tutor.conversation_id,exercise_id=item['id'],value=str(item['options'].index(ex['answers'][0])+1))
        self.assertEqual(self.item('Hi')['skills']['recognition']['latest'],'partial')
        item=self.send(s,action='exercise')['board']['exercise'];ex=json.loads(s.tutor.exercises._row(item['id'])['payload'])
        self.send(s,action='answer',conversation_id=s.tutor.conversation_id,exercise_id=item['id'],value=str(next(i for i,v in enumerate(item['options'],1) if v!=ex['answers'][0])))
        self.assertEqual(self.item('Good morning')['skills']['recognition']['latest'],'incorrect');self.assertEqual(st['vocabulary']['production']['correct'],0)
    def test_review_alternative_contraction_and_profile_isolation(self):
        s=self.open();acq=s.tutor.exercises.acquisition
        with self.db.conn:acq.introduce_locked('en.introductions')
        v=self.item("What's your name?");e=s.tutor.exercises
        item=e.create_review(f'{v["id"]} production');self.assertNotIn('answers',item)
        result=e.submit(item['id'],'What is your name?');self.assertEqual(result['method'],'exact');self.assertEqual(result['vocabulary_observation']['result'],'correct')
        other=self.db.get_or_create_profile('Other','en');self.assertEqual(PersonalVocabulary(self.db,other['id']).list(),[])
        self.assertEqual(s.state()['lesson']['current']['phase'],'intro')
    def test_archive_respected(self):
        s=self.open();vid=self.item('Hi')['id'];self.v.archive(vid)
        self.answer(s);self.assertEqual(self.v.get(vid)['skills']['recognition']['latest'],'unassessed');self.assertEqual(self.v.get(vid)['archived'],1)
        self.send(s,action='new');self.assertEqual(self.v.get(vid)['archived'],1)
    def test_complete_a0_with_initiative_and_vocabulary(self):
        s=self.open();e=s.tutor.exercises;acq=e.acquisition
        a0={b:g for b,g in e.pedagogy.blocks.items() if acq.levels[b]=='A0'}
        # The next A1 lesson is introduced automatically on the last A0 answer.
        expected={(r['text'],r['translation']) for b in [*a0,'en.a1.g01'] for r in acq.entries(b)}
        answers=0
        for bid,goals in a0.items():
            self.assertEqual(s.state()['lesson']['current']['id'],bid)
            self.assertIn(s.tutor.lesson.current().title,s.state()['history'][-1]['content'])
            for _ in range(3*len(goals)):
                state,result=self.answer(s);self.assertEqual(result['result'],'correct');answers+=1
        self.assertEqual(answers,102)
        self.assertEqual(state['lesson']['current']['id'],'en.a1.g01')
        self.assertEqual(state['lesson']['levels']['A0']['completed'],15)
        self.assertEqual(state['lesson']['levels']['A0']['audio_deferred'],3)
        self.assertEqual({(r['text'],r['translation']) for r in self.v.list(limit=500)},expected)
        self.assertEqual(state['vocabulary']['saved'],len(expected))
        self.assertEqual(state['reviews']['total_cards'],2*len(expected))
        self.assertEqual(self.model.calls,[]);self.assertEqual(self.model.extractions,[])
        self.assertTrue(all(r['role']=='assistant' for r in state['history']))
    def test_valid_unlisted_synonym_does_not_claim_specific_word_recalled(self):
        s=self.open()
        for _ in range(4):self.answer(s)
        item=self.send(s,action='exercise')['board']['exercise']
        self.assertEqual(item['kind'],'free_response')
        with patch.object(s.tutor.exercises,'_extract',return_value=json.dumps({'result':'correct','feedback':'Естественное приветствие.','evidence':'Hi there!'})):
            self.send(s,action='answer',conversation_id=s.tutor.conversation_id,exercise_id=item['id'],value='Hi there!')
        result=next(event['data'] for event in reversed(self.events) if event['event']=='result')
        self.assertEqual(result['result'],'correct');self.assertNotIn('vocabulary_observation',result)
        self.assertEqual(self.item('Hi')['skills']['production']['latest'],'unassessed')
        self.assertEqual(self.item('Hello')['skills']['production']['latest'],'unassessed')
    def test_migration_from_v5_preserves_actual_history(self):
        c=self.db.create_conversation(self.p['id']);self.db.save_turn(c,'hello','hi')
        with self.db.conn:
            self.db.conn.execute('drop index idx_turn_initiative')
            self.db.conn.execute('alter table turns drop column initiative_key')
            self.db.conn.execute('pragma user_version=5')
        reopened=Storage(self.path)
        try:
            self.assertEqual(reopened.conn.execute('pragma user_version').fetchone()[0],10)
            self.assertEqual(reopened.load_history(c),[{'role':'user','content':'[Input mode: text]\nhello'},{'role':'assistant','content':'hi'}])
            s=self.open(reopened);self.assertEqual(len(s.state()['history']),3)
            self.assertEqual(s.state()['history'][0]['content'],'hello')
        finally:reopened.close()
