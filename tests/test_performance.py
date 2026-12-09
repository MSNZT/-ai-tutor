from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from ai_tutor.memory.storage import Storage
from ai_tutor.memory.vocabulary import PersonalVocabulary
from ai_tutor.memory.repetition import Repetition
from ai_tutor.memory.extraction import Memory
from ai_tutor.inference.llm import fit_messages
from test_repetition import Scheduler, Card, Rating
import test_hybrid_cache

NOW=datetime(2030,1,1,tzinfo=timezone.utc)

class PerformanceTests(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'db';self.db=Storage(self.path);self.addCleanup(self.db.close)
        self.pid=self.db.get_or_create_profile('student','en')['id']
        self.v=PersonalVocabulary(self.db,self.pid)
        self.a=self.v.add('hello',translation='привет')['id']
        self.b=self.v.add('bye',translation='пока')['id']
        self.v.observe(self.a,'recognition','correct','привет')
        self.v.observe(self.b,'recognition','correct','пока')
        p=patch('ai_tutor.memory.repetition.load_fsrs',side_effect=lambda:(Scheduler(),Card,Rating));p.start();self.addCleanup(p.stop)

    def r(self):return Repetition(self.db.conn,self.pid)
    def oracle(self):return Repetition(self.db.conn,self.pid,backend=(Scheduler(),Card,Rating)).cards(NOW)

    def test_only_changed_card_replayed(self):
        r=self.r();initial=r.cards(NOW);self.assertEqual(r.replayed_observations,2)
        r=self.r();self.assertEqual(r.cards(NOW),initial);self.assertEqual(r.replayed_observations,0)
        c=self.db.create_conversation(self.pid);self.db.save_turn(c,'hello','hi')
        self.assertEqual(r.cards(NOW),initial);self.assertEqual(r.replayed_observations,0)
        self.v.observe(self.a,'production','correct','hello')
        self.assertEqual(r.cards(NOW),self.oracle());self.assertEqual(r.replayed_observations,2)
        self.assertEqual(r.cache_hits,1)

    def test_cross_connection_edit_delete(self):
        r=self.r();r.cards(NOW)
        other=Storage(self.path)
        try:
            with other.conn:other.conn.execute('update vocabulary_observations set result=\'incorrect\' where vocabulary_id=?',(self.a,))
            self.assertEqual(r.cards(NOW),self.oracle());self.assertEqual(r.replayed_observations,1)
            with other.conn:other.conn.execute('delete from vocabulary_observations where vocabulary_id=?',(self.a,))
            self.assertEqual(r.cards(NOW),self.oracle());self.assertEqual(r.cache_hits,1)
        finally:other.close()

    def test_rollback_does_not_publish_stale_card(self):
        r=self.r();initial=r.cards(NOW)
        self.db.conn.execute('begin immediate')
        self.db.conn.execute("update vocabulary_observations set result='incorrect' where vocabulary_id=?",(self.a,))
        self.assertNotEqual(r.cards(NOW),initial)
        self.db.conn.rollback();self.assertEqual(r.cards(NOW),initial)
        with self.db.conn:self.db.conn.execute("update vocabulary_observations set result='partial' where vocabulary_id=?",(self.a,))
        self.assertEqual(r.cards(NOW),self.oracle())

    def test_archive_delete_and_profile_isolation(self):
        r=self.r();r.cards(NOW)
        self.v.archive(self.a);self.assertEqual(len(r.cards(NOW)),2)
        self.v.archive(self.a,False);self.assertEqual(r.cards(NOW),self.oracle())
        other=self.db.get_or_create_profile('other','en')['id'];PersonalVocabulary(self.db,other).add('hi',translation='привет')
        self.assertEqual(len(Repetition(self.db.conn,other).cards(NOW)),2)
        self.assertEqual(r.cards(NOW),self.oracle())
        with self.db.conn:self.db.conn.execute('delete from personal_vocabulary where id=?',(self.a,))
        self.assertEqual(len(r.cards(NOW)),2)

    def test_due_recomputed_not_cached(self):
        r=self.r();self.assertTrue(all(c['due'] for c in r.cards(NOW)))
        earlier=datetime(2000,1,1,tzinfo=timezone.utc)
        self.assertFalse(any(c['due'] for c in r.cards(earlier)))
        self.assertEqual(r.replayed_observations,0)
        self.assertEqual(r.cards(NOW,vocabulary_ids=[self.b]),[c for c in self.oracle() if c['vocabulary_id']==self.b])

    def test_memory_backlog_bounded_and_preserved(self):
        c=self.db.create_conversation(self.pid)
        ids=[self.db.save_turn(c,'hello','hi') for _ in range(19)]
        calls=[]
        mem=Memory(self.db,SimpleNamespace(extract=lambda *args: calls.append(args) or '{"facts":[],"events":[]}'))
        self.assertFalse(mem.sync(self.pid,'en',max_batches=1));self.assertEqual(len(calls),1)
        self.assertEqual(mem.cursor('memory_cursor',self.pid),ids[5])
        self.assertTrue(mem.sync(self.pid,'en'));self.assertEqual(len(calls),4)
        self.assertEqual(mem.cursor('memory_cursor',self.pid),ids[-1])

    def test_prompt_fitting_large_history(self):
        history=[{'role':role,'content':'x'*150} for _ in range(128) for role in ('user','assistant')]
        lengths=[]
        def render(messages):
            tokens=list(''.join(m['content'] for m in messages));lengths.append(len(tokens));return tokens
        messages,tokens=fit_messages(render,'system',history,'current',4096)
        self.assertLessEqual(len(tokens),4096);self.assertEqual(len(messages),28)
        self.assertLess(max(lengths),6000);self.assertLess(len(lengths),10)
        self.assertEqual(messages[0]['content'],'system');self.assertEqual(messages[-1]['content'],'current')

    def test_prefix_cap_keeps_entire_prompt(self):
        # Reuse the hybrid cache double without importing MLX.
        fixture=test_hybrid_cache.HybridTests('test_reuse_and_reference_isolation');fixture.setUp();m=fixture.m
        m.config.prefix_cache_tokens=4
        seen=[];generate=m.generate_tokens
        def observe(*args,prompt,**kwargs):
            seen.append((m.cached.copy(),prompt.copy()));yield from generate(*args,prompt=prompt,**kwargs)
        m.generate_tokens=observe
        fixture.turn('long request',ref='material')
        self.assertEqual(len(m.cached),4)
        self.assertEqual(''.join(seen[0][0]+seen[0][1]),'slong request\n\n[Reference material: use only if relevant]\nmaterial\n[/Reference material]!')
