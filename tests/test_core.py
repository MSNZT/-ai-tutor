import json
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from ai_tutor.audio.processing import SpeechBuffer, prepare_text, speech_language, pcm16, resample, save_wav
from ai_tutor.audio.player import AudioPlayer
from ai_tutor.config import Config
from ai_tutor.inference.llm import LLM, fit_context, reusable_prefix
from ai_tutor.memory.storage import Storage
from ai_tutor.memory.migrations import SCHEMA
from ai_tutor.memory.extraction import Memory, validate
from ai_tutor.tutor.knowledge import KnowledgeBase
from ai_tutor.tutor.engine import Tutor
from ai_tutor.tutor.prompts import system_prompt


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/'test.db'
        self.db=Storage(self.path)
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.db.close)

    def test_profile_and_history(self):
        en=self.db.get_or_create_profile('a','en','A1','daniel')
        es=self.db.get_or_create_profile('b','es')
        c=self.db.create_conversation(en['id'])
        tid=self.db.save_turn(c,'hello','привет','speech')
        self.db.audio_status(tid,'failed')
        self.assertIn('[Input mode: speech]',self.db.load_history(c)[0]['content'])
        self.assertEqual(self.db.conn.execute('select audio_status from turns').fetchone()[0],'failed')
        self.assertEqual(self.db.count_turns(self.db.get_latest_conversation(es['id'])),0)
        self.assertEqual(self.db.get_or_create_profile('a')['level'],'A1')
        with self.assertRaises(ValueError):self.db.get_or_create_profile('a','es')

    def test_integrity(self):
        a=self.db.get_or_create_profile('a')['id'];b=self.db.get_or_create_profile('b')['id']
        turn=self.db.save_turn(self.db.create_conversation(a),'Alex','Hi')
        for pid,sid in ((b,turn),(a,9999)):
            with self.assertRaises(sqlite3.IntegrityError),self.db.conn:
                self.db.conn.execute('insert into profile_facts(profile_id,key,value,source_turn_id) values(?,?,?,?)',(pid,'name','Alex',sid))
            with self.assertRaises(sqlite3.IntegrityError),self.db.conn:
                self.db.conn.execute("insert into learning_events(profile_id,source_turn_id,kind,original,correction,topic) values(?,?,'word','Alex','','vocabulary')",(pid,sid))
        with self.db.conn:
            self.db.conn.execute('insert into profile_facts(profile_id,key,value,source_turn_id) values(?,?,?,?)',(a,'name','Alex',turn))
            self.db.conn.execute('delete from turns where id=?',(turn,))
        self.assertEqual(self.db.conn.execute('select count(*) from profile_facts').fetchone()[0],0)

    def test_migrate_old_schema(self):
        path=Path(self.tmp.name)/'legacy.db'
        conn=sqlite3.connect(path);conn.executescript(SCHEMA)
        conn.executescript("insert into profiles(id,name) values(7,'legacy');insert into conversations(id,profile_id) values(11,7);insert into turns(id,conversation_id,user_text,assistant_text) values(19,11,'Меня зовут Алекс','Привет');insert into profile_facts(profile_id,key,value,source_turn_id) values(7,'name','Алекс',19);insert into memory_cursor values(7,19);")
        conn.close()
        migrated=Storage(path)
        try:
            row=migrated.get_or_create_profile('legacy')
            self.assertEqual((row['id'],row['target_language'],row['level'],row['voice']),(7,'en','A0','daniel'))
            self.assertEqual(migrated.conn.execute('select source from turns where id=19').fetchone()[0],'unknown')
            self.assertEqual(Memory(migrated,None).facts(7),{'name':'Алекс'})
            self.assertEqual(Memory(migrated,None).cursor('memory_cursor',7),19)
        finally:migrated.close()
        again=Storage(path);again.close()

    def test_memory_atomic_and_idempotent(self):
        profile=self.db.get_or_create_profile('a')['id'];c=self.db.create_conversation(profile)
        a=self.db.save_turn(c,'Меня зовут Алекс','Привет')
        b=self.db.save_turn(c,'I can speaks','I can speak')
        calls=[]
        def extract(*args):
            calls.append(args)
            return json.dumps({'facts':[{'source_id':a,'key':'name','value':'Алекс'}],'events':[{'source_id':b,'kind':'error','original':'can speaks','correction':'can speak','topic':'verb_form'}]})
        mem=Memory(self.db,SimpleNamespace(extract=extract))
        self.assertTrue(mem.sync(profile,'en'));self.assertTrue(mem.sync(profile,'en'))
        self.assertEqual(len(calls),1);self.assertEqual(mem.facts(profile),{'name':'Алекс'})
        self.assertEqual(mem.progress(profile)['total_errors'],1)
        d=self.db.save_turn(c,'new','ok')
        mem.llm.extract=lambda *_:'not json'
        self.assertFalse(mem.sync(profile,'en'))
        self.assertEqual(mem.cursor('memory_cursor',profile),b)
        self.assertEqual(mem.cursor('learning_cursor',profile),b)
        self.assertGreater(d,b)

    def test_old_cursors_independent(self):
        p=self.db.get_or_create_profile('a')['id'];c=self.db.create_conversation(p)
        tid=self.db.save_turn(c,'I fine','I am fine')
        with self.db.conn:self.db.conn.execute('insert into memory_cursor values(?,?)',(p,tid))
        raw=json.dumps({'facts':[],'events':[{'source_id':tid,'kind':'error','original':'I fine','correction':'I am fine','topic':'verb_form'}]})
        m=Memory(self.db,SimpleNamespace(extract=lambda *_:raw));self.assertTrue(m.sync(p,'en'));self.assertEqual(m.progress(p)['total_errors'],1)


class PureTests(unittest.TestCase):
    def test_no_lost_text(self):
        self.assertEqual(prepare_text('I work / you work / they work.'),'I work / you work / they work.')
        self.assertEqual(prepare_text('https://example.com/docs'),'https://example.com/docs')
        self.assertEqual(prepare_text('**I am fine.**'),'I am fine.')

    def test_segments(self):
        text='Например: I am fine. (Я в порядке.) Следующая фраза достаточно длинная. Отлично!'
        b=SpeechBuffer(first=12,subsequent=20,maximum=150)
        parts=[]
        for char in text:parts.extend(b.feed(char))
        parts.extend(b.flush())
        self.assertEqual(' '.join(parts),text)
        self.assertIn('(Я в порядке.)',parts[0])

    def test_context_limit(self):
        history=[{'role':'user','content':'old'},{'role':'assistant','content':'reply'}]*5
        render=lambda messages:[m['content'] for m in messages]
        self.assertEqual(fit_context(render,'system',history,'current',4),['system','old','reply','current'])
        with self.assertRaises(ValueError):fit_context(render,'s',[],'u',1)
        self.assertTrue(reusable_prefix([1,2],[1,2,3]));self.assertFalse(reusable_prefix([1,2],[1,3,4]));self.assertFalse(reusable_prefix([1,2],[1,2]))

    def test_speech_memory_conservative(self):
        rows=[{'id':1,'user_text':'I fine','source':'speech'}]
        raw=json.dumps({'facts':[],'events':[{'source_id':1,'kind':'error','original':'I fine','correction':'I am fine','topic':'verb_form'}]})
        self.assertEqual(validate(raw,rows,0,0),([],[]))
        with self.assertRaises(ValueError):validate(raw,[],0,0)

    def test_audio_processing(self):
        audio=np.zeros(4800,dtype=np.float32)
        self.assertEqual(len(resample(audio,48000)),1600)
        self.assertEqual(pcm16(np.array([-2,0,2])).tolist(),[-32767,0,32767])
        with self.assertRaises(ValueError):pcm16([float('nan')])
        self.assertEqual(speech_language('Hola amigo','es'),'es')
        self.assertEqual(speech_language('Привет amigo','es'),'auto')
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'test.wav';player=AudioPlayer(enabled=False,save_path=path)
            player.push(audio,48000);player.finish();player.close()
            self.assertTrue(path.is_file());self.assertAlmostEqual(player.duration,.1)

    def test_knowledge(self):
        kb=KnowledgeBase(Config().knowledge)
        self.assertIn('going to school',kb.search('Что значит gonna?','en'))
        self.assertIn('está muerto',kb.search('ser и estar','es'))
        self.assertEqual(kb.search('gonna','es'),'')

    def test_prompt(self):
        self.assertIn('Spanish',system_prompt({'target_language':'es','level':'A2'},'{}'))
        self.assertIn('Input mode: speech',system_prompt({'target_language':'en','level':'A0'},'{}'))


class OrchestrationTests(unittest.TestCase):
    def test_tts_error_does_not_lose_dialog(self):
        class FakeLLM:
            last_prompt_tokens=50;last_reused=0
            def reset(self):pass
            def stream(self,*args):
                yield 'Привет, это достаточно длинная первая фраза. '
                yield 'А это вторая фраза.'
        class BrokenTTS:
            def stream(self,*args,**kwargs):
                raise RuntimeError('synthetic fault')
                yield None
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
            db=Storage(Path(tmp)/'db');profile=db.get_or_create_profile('test')
            try:
                llm=FakeLLM();tutor=Tutor(db,profile,llm,BrokenTTS(),KnowledgeBase(Config().knowledge),Memory(db,llm),play=False)
                answer=tutor.respond('hello')
                row=db.conn.execute('select * from turns').fetchone()
                self.assertIn('вторая фраза',answer);self.assertEqual(row['assistant_text'],answer);self.assertEqual(row['audio_status'],'failed')
                tutor.tts=None;tutor.respond('next')
                self.assertEqual(db.count_turns(tutor.conversation_id),2)
                self.assertEqual(db.conn.execute('select audio_status from turns order by id desc limit 1').fetchone()[0],'skipped')
            finally:db.close()

    def test_llm_cache_exact_and_cancel(self):
        model=LLM.__new__(LLM);model.config=Config();model.model=None;model.tokenizer=None;model.sampler=None;model.processors=[]
        model.make_cache=lambda _: [SimpleNamespace(offset=0),SimpleNamespace(offset=0)]
        # Generation-only marker is not present in the canonical assistant history.
        model.render=lambda messages,generation=True:[ord(ch) for ch in ''.join(m['content'] for m in messages)+('!' if generation else '')]
        def prefill(tokens):
            for layer in model.cache:layer.offset+=len(tokens)
        model._prefill=prefill
        def generate(*args, prompt,prompt_cache,**kwargs):
            for layer in prompt_cache:layer.offset+=len(prompt)+1
            yield SimpleNamespace(token=ord('x'),text='x')
        model.generate_tokens=generate;model.reset()
        self.assertEqual(''.join(model.stream('s',[],'u')),'x')
        self.assertEqual(model.cached,list(map(ord,'su')))
        self.assertEqual(''.join(model.stream('s',[{'role':'user','content':'u'},{'role':'assistant','content':'x'}],'v')),'x')
        self.assertEqual(model.last_reused,2)
        self.assertEqual(model.cached,list(map(ord,'suxv')))
        self.assertEqual(''.join(model.stream('s',[{'role':'user','content':'u'},{'role':'assistant','content':'x'},{'role':'user','content':'v'},{'role':'assistant','content':'x'}],'w',reference='temporary')),'x')
        self.assertEqual(model.last_reused,4)
        self.assertEqual(model.cached,list(map(ord,'suxvxw')))
        self.assertEqual(''.join(model.stream('s',[{'role':'user','content':'u'},{'role':'assistant','content':'x'},{'role':'user','content':'v'},{'role':'assistant','content':'x'},{'role':'user','content':'w'},{'role':'assistant','content':'x'}],'y')),'x')
        self.assertEqual(model.last_reused,6)
        stream=model.stream('s',[],'q');next(stream);stream.close()
        self.assertIsNone(model.cache)


if __name__=='__main__':unittest.main()
