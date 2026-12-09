import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from ai_tutor.memory.storage import Storage
from ai_tutor.memory.free_talk import recall, context, MAX_CONTEXT_CHARS
from ai_tutor.memory.extraction import Memory
from ai_tutor.tutor.engine import Tutor
from ai_tutor.tutor.knowledge import KnowledgeBase
from ai_tutor.tutor.curriculum import Curriculum
from test_lesson_session import FakeLLM

ROOT = Path(__file__).resolve().parents[1]

class FreeMemoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'test.db'
        self.db = Storage(self.path); self.addCleanup(self.db.close)
        self.p = self.db.get_or_create_profile('one','en')
        self.pid = self.p['id']
        self.old = self.db.create_conversation(self.pid,'free')
        self.new = self.db.create_conversation(self.pid,'free')

    def test_isolation_and_relevance(self):
        a = self.db.save_turn(self.old,'I like photography','Great!')
        self.db.save_turn(self.old,'I like tennis','Cool')
        study = self.db.create_conversation(self.pid,'study')
        self.db.save_turn(study,'photography secret study','ok')
        other = self.db.create_conversation(self.db.get_or_create_profile('two','es')['id'],'free')
        self.db.save_turn(other,'photography secret other','ok')
        rows = recall(self.db,self.pid,self.new,'Tell me about photography')
        self.assertEqual(rows[0]['turn_id'],a)
        self.assertNotIn('secret',context(rows))
        self.assertEqual(recall(self.db,self.pid,other,'photography'),[])
        self.assertEqual(recall(self.db,self.pid,study,'photography'),[])

    def test_old_assistant_policy_not_recalled(self):
        self.db.save_turn(self.old,'I like space','Never mix Russian and English.')
        rows = recall(self.db,self.pid,self.new,'space')
        self.assertTrue(rows)
        self.assertIn('I like space',context(rows))
        self.assertNotIn('Never mix Russian',context(rows))
        self.assertNotIn('assistant',rows[0])

    def test_recent_active_turns_excluded_older_available(self):
        old = self.db.save_turn(self.new,'I play guitar','Nice')
        for i in range(8): self.db.save_turn(self.new,'guitar recent '+str(i),'ok')
        self.assertEqual([x['turn_id'] for x in recall(self.db,self.pid,self.new,'guitar')],[old])

    def test_bounded_context_and_restart(self):
        for _ in range(10): self.db.save_turn(self.old,'music '*1000,'long '*1000)
        reopened = Storage(self.path)
        try: rows = recall(reopened,self.pid,self.new,'music')
        finally: reopened.close()
        import json
        self.assertTrue(rows)
        self.assertLessEqual(len(json.dumps(rows,ensure_ascii=False)),MAX_CONTEXT_CHARS)
        self.assertLessEqual(len(rows),4)

    def test_deleted_turn_not_recalled(self):
        tid = self.db.save_turn(self.old,'I like cycling','ok')
        with self.db.conn: self.db.conn.execute('delete from turns where id=?',(tid,))
        self.assertEqual(recall(self.db,self.pid,self.new,'cycling'),[])

    def test_tutor_new_conversation_and_study_isolation(self):
        llm=FakeLLM(); memory=Memory(self.db,llm)
        curriculum=Curriculum(ROOT/'resources/curriculum',ROOT/'resources/knowledge')
        t=Tutor(self.db,self.p,llm,None,KnowledgeBase(ROOT/'resources/knowledge'),memory,curriculum=curriculum,mode='free',play=False)
        self.db.save_turn(self.old,'I like guitar','Great')
        before=t.lesson.status()
        with redirect_stdout(StringIO()): t.respond('Tell me about guitar')
        self.assertIn('I like guitar',llm.calls[-1][3])
        self.assertEqual(t.last_metrics['free_memory_turns'],1)
        self.assertEqual(t.lesson.status(),before)
        self.assertTrue(t.sync()); self.assertEqual(llm.extractions,[])
        t.switch_mode('study')
        with redirect_stdout(StringIO()): t.respond('Tell me about guitar')
        self.assertNotIn('I like guitar',llm.calls[-1][3])
        self.assertEqual(t.last_metrics['free_memory_turns'],0)
