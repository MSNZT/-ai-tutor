import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from contextlib import redirect_stdout
from io import StringIO
from ai_tutor.tutor.knowledge import KnowledgeBase
from ai_tutor.memory.storage import Storage
from ai_tutor.memory.extraction import Memory

class RepairTests(unittest.TestCase):
    def setUp(self):
        self.kb = KnowledgeBase(Path(__file__).resolve().parents[1] / 'resources/knowledge')

    def test_spanish_coverage(self):
        for query, expected in [('Me gusta los libros','gustar'), ('В чём разница между por и para?', 'por_para'), ('В чём разница между tú и usted?', 'address_register'), ('Estoy 20 años','tener_age'), ('Estoy 25 años','tener_age')]:
            with self.subTest(query=query):
                self.assertIn(expected, [x['id'] for x in self.kb.lookup(query,'es')])

    def test_debug(self):
        with patch.dict('os.environ',{'AI_TUTOR_DEBUG_KNOWLEDGE':'1'}), redirect_stdout(StringIO()) as out:
            self.kb.search('Me gusta los libros','es')
        self.assertIn('Knowledge: es gustar', out.getvalue())

    def test_memory_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Storage(Path(tmp)/'test.db'); self.addCleanup(db.close)
            pid = db.get_or_create_profile('a','es')['id']
            tid = db.save_turn(db.create_conversation(pid),'Что значит hola?','Привет')
            word = dict(source_id=tid,kind='word',original='hola',correction='привет',topic='vocabulary')
            invalid = json.dumps(dict(facts=[],events=[word]))
            valid = json.dumps(dict(facts=[],events=[dict(word,correction='')]))
            replies = iter([invalid, valid]); calls=[]
            def extract(prompt,payload):
                calls.append(prompt); return next(replies)
            mem = Memory(db,SimpleNamespace(extract=extract))
            self.assertTrue(mem.sync(pid,'es')); self.assertEqual(len(calls),2)
            self.assertIn('Invalid word event',calls[1]); self.assertEqual(mem.cursor('learning_cursor',pid),tid)
            self.assertEqual(mem.progress(pid)['practiced_words_count'],1)
            self.assertTrue(mem.sync(pid,'es')); self.assertEqual(len(calls),2)

    def test_failed_retry_preserves_cursor(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=Storage(Path(tmp)/'test.db'); self.addCleanup(db.close)
            pid=db.get_or_create_profile('a')['id'];db.save_turn(db.create_conversation(pid),'hello','hi')
            calls=[]
            def extract(*args): calls.append(args); return 'not json'
            mem=Memory(db,SimpleNamespace(extract=extract))
            self.assertFalse(mem.sync(pid,'en')); self.assertEqual(len(calls),2)
            self.assertEqual(mem.cursor('memory_cursor',pid),0);self.assertEqual(mem.cursor('learning_cursor',pid),0)

if __name__=='__main__': unittest.main()
