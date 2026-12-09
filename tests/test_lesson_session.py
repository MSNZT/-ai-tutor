import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from ai_tutor.memory.storage import Storage
from ai_tutor.memory.extraction import Memory
from ai_tutor.tutor.curriculum import Curriculum
from ai_tutor.tutor.lesson import LessonEngine
from ai_tutor.tutor.session import SessionControls
from ai_tutor.tutor.engine import Tutor
from ai_tutor.tutor.knowledge import KnowledgeBase

ROOT=Path(__file__).resolve().parents[1]

class FakeLLM:
    last_prompt_tokens=0
    last_reused=0
    def __init__(self):self.calls=[];self.extractions=[];self.resets=0
    def reset(self):self.resets+=1
    def stream(self,prompt,history,user,reference):
        self.calls.append((prompt,history,user,reference));yield 'OK'
    def extract(self,prompt,payload):
        self.extractions.append(json.loads(payload));return '{"facts":[],"events":[]}'

class LessonSessionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'db.sqlite'
        self.db=Storage(self.path);self.addCleanup(self.db.close)
        self.en=self.db.get_or_create_profile('English','en','A0')
        self.es=self.db.get_or_create_profile('Spanish','es')
        self.curriculum=Curriculum(ROOT/'resources/curriculum',ROOT/'resources/knowledge')
        self.engine=LessonEngine(self.db,self.en,self.curriculum)

    def test_start_a0_and_completion(self):
        s=self.engine.status();self.assertEqual(s['current']['level'],'A0');self.assertEqual(s['total'],248)
        bid=s['current']['id'];self.engine.advance(bid,'intro');self.engine.advance(bid,'practice')
        with self.assertRaises(ValueError):self.engine.advance(bid,'check')
        self.assertEqual(self.engine.status()['completed'],0)
        result=self.engine.advance(bid,'check',evidence='Manual review')
        self.assertEqual(result['completed'],1);self.assertEqual(result['percent'],0.4)
        self.assertNotEqual(result['current']['id'],bid)
        self.assertEqual(self.engine.map()[0]['status'],'completed')
        self.assertEqual(self.db.get_or_create_profile('English')['level'],'A0')

    def test_stale_action_and_profile_isolation(self):
        b=self.engine.current();self.engine.advance(b.id,'intro')
        with self.assertRaises(ValueError):self.engine.advance(b.id,'intro')
        with self.assertRaises(ValueError):self.engine.advance('es.greetings','practice')
        self.assertEqual(LessonEngine(self.db,self.es,self.curriculum).status()['current']['phase'],'intro')
        other=Storage(self.path)
        try:self.assertEqual(LessonEngine(other,self.en,self.curriculum).status()['current']['phase'],'practice')
        finally:other.close()

    def test_all_blocks_reachable(self):
        for profile in (self.en,self.es):
            done=set();lang=profile['target_language']
            while (block:=self.curriculum.next_block(lang,done)) is not None:done.add(block.id)
            self.assertEqual(len(done),248)

    def test_mode_history_and_memory_isolation(self):
        pid=self.en['id'];study=self.db.create_conversation(pid);free=self.db.create_conversation(pid,'free')
        t1=self.db.save_turn(study,'study 1','ok');t2=self.db.save_turn(free,'private free talk','ok');t3=self.db.save_turn(study,'study 2','ok')
        self.assertEqual(self.db.get_latest_conversation(pid),study)
        self.assertEqual(self.db.get_latest_conversation(pid,'free'),free)
        llm=FakeLLM();memory=Memory(self.db,llm);self.assertTrue(memory.sync(pid,'en'))
        self.assertEqual([r['id'] for batch in llm.extractions for r in batch],[t1,t3])
        with self.assertRaises(sqlite3.IntegrityError),self.db.conn:
            self.db.conn.execute("insert into profile_facts(profile_id,key,value,source_turn_id) values(?,?,?,?)",(pid,'name','private',t2))
        with self.assertRaises(sqlite3.IntegrityError),self.db.conn:
            self.db.conn.execute("update conversations set mode='study' where id=?",(free,))

    def test_tutor_reference_and_free_switch(self):
        llm=FakeLLM();t=Tutor(self.db,self.en,llm,None,KnowledgeBase(ROOT/'resources/knowledge'),Memory(self.db,llm),curriculum=self.curriculum,play=False)
        study=t.conversation_id;block=t.lesson.current()
        with redirect_stdout(StringIO()):t.respond('hello')
        self.assertIn(block.id,llm.calls[-1][3]);self.assertIn('level A0',llm.calls[-1][0]);self.assertEqual(t.lesson.status()['completed'],0)
        t.advance_lesson(block.id,'intro');t.switch_mode('free')
        self.assertNotEqual(t.conversation_id,study)
        with redirect_stdout(StringIO()):t.respond('hello')
        self.assertNotIn('Learning block',llm.calls[-1][3]);self.assertIn('Free conversation mode',llm.calls[-1][0]);self.assertEqual(llm.calls[-1][1],[])
        self.assertTrue(t.sync());self.assertEqual(llm.extractions,[])
        with self.assertRaises(ValueError):t.advance_lesson(block.id,'practice')
        t.switch_mode('study');self.assertEqual(t.conversation_id,study);self.assertEqual(t.lesson.status()['current']['phase'],'practice')
        t.controls.pause()
        with self.assertRaises(ValueError):t.respond('not sent')
        t.controls.resume();self.assertEqual(self.db.count_turns(study),1)

    def test_question_outside_current_lesson_preserves_state(self):
        llm=FakeLLM();t=Tutor(self.db,self.en,llm,None,KnowledgeBase(ROOT/'resources/knowledge'),Memory(self.db,llm),curriculum=self.curriculum,play=False)
        before=t.lesson.status()
        with redirect_stdout(StringIO()):t.respond('Покажи разницу между Present Simple и Present Continuous.')
        reference=llm.calls[-1][3]
        self.assertIn('Course navigation only',reference)
        self.assertNotIn('Course background',reference)
        self.assertNotIn('Could you say that again',reference)
        self.assertIn('Rule [course.en.a1.g16]',reference)
        self.assertIn('Rule [present_simple]',reference)
        self.assertEqual(t.lesson.status(),before)

    def test_manual_input_gate(self):
        c=SessionControls('confirm');self.assertIsNone(c.receive('wrong'))
        with self.assertRaises(ValueError):c.receive('second')
        with self.assertRaises(ValueError):c.set_input_mode('auto')
        c.discard();self.assertIsNone(c.receive('right'));c.pause()
        with self.assertRaises(ValueError):c.send()
        c.resume();self.assertEqual(c.send(),'right');self.assertIsNone(c.draft)
        c.set_input_mode('auto');self.assertEqual(c.receive('auto text'),'auto text')
        c.pause()
        with self.assertRaises(ValueError):c.receive('ignored')
