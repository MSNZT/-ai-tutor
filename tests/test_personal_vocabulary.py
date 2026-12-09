import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from types import SimpleNamespace
from ai_tutor.memory.storage import Storage
from ai_tutor.memory.vocabulary import PersonalVocabulary
from ai_tutor.tutor.lexicon import LearningLexicon, build_lexicon
from ai_tutor.tutor.curriculum import Curriculum

ROOT = Path(__file__).resolve().parents[1]

class VocabularyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'tutor.db'
        self.storage = Storage(self.path); self.addCleanup(self.storage.close)
        self.en = self.storage.get_or_create_profile('English','en')['id']
        self.es = self.storage.get_or_create_profile('Spanish','es')['id']
        self.v = PersonalVocabulary(self.storage,self.en)

    def test_senses_and_dedup(self):
        a = self.v.add('run',sense='бежать',pos='verb',translation='бежать')
        b = self.v.add('RUN',sense='бежать',pos='VERB',translation='другое')
        c = self.v.add('run',sense='управлять',pos='verb')
        self.assertEqual(a['id'],b['id']); self.assertEqual(b['translation'],'бежать')
        self.assertNotEqual(a['id'],c['id']); self.assertEqual(self.v.stats()['saved'],2)
        self.assertEqual(self.v.stats()['production']['unassessed'],2)

    def test_observations_independent_and_replay(self):
        i = self.v.add('make a decision',kind='collocation')['id']
        self.v.observe(i,'recognition','correct','translation given',event_key='exercise:1')
        self.v.observe(i,'recognition','correct','translation given',event_key='exercise:1')
        self.assertEqual(self.v.get(i)['skills']['recognition']['correct'],1)
        self.assertEqual(self.v.get(i)['skills']['production']['latest'],'unassessed')
        self.v.observe(i,'production','incorrect','do a decision')
        self.v.observe(i,'production','partial','needed a prompt')
        self.v.observe(i,'production','correct','used independently')
        self.assertEqual(self.v.stats()['production']['correct'],1)
        self.assertEqual(len(self.v.history(i)),4)
        with self.assertRaises(ValueError): self.v.observe(i,'recognition','incorrect','other',event_key='exercise:1')

    def test_isolation(self):
        i = self.v.add('hello')['id']; es = PersonalVocabulary(self.storage,self.es)
        self.assertEqual(es.list(),[])
        for action in (lambda:es.get(i),lambda:es.observe(i,'production','correct','x'),lambda:es.archive(i),lambda:es.history(i)):
            with self.assertRaises(KeyError): action()
        entry = dict(language='en',text='hi',kind='word',sense='',pos='',level='A0',translation='',example='',register='',region='',id='en.test')
        with self.assertRaises(ValueError): es.save(SimpleNamespace(get=lambda _:entry),'en.test')

    def test_archive_and_filters(self):
        i = self.v.add('hello',level='A0')['id']; self.v.add('a good idea',kind='collocation',level='A1')
        self.assertEqual(len(self.v.list(kind='collocation',level='A1')),1)
        self.v.observe(i,'recognition','correct','translated')
        self.v.archive(i)
        self.assertEqual(self.v.stats()['archived'],1)
        self.assertEqual(self.v.stats()['recognition']['correct'],0)
        with self.assertRaises(ValueError): self.v.observe(i,'recognition','correct','again')
        self.v.archive(i,False)
        self.assertEqual(self.v.stats()['recognition']['correct'],1)

    def test_persistence_migration_and_cascade(self):
        c = self.storage.create_conversation(self.en)
        t = self.storage.save_turn(c,'hello','hi')
        i = self.v.add('hello')['id']; self.v.observe(i,'recognition','correct','translated')
        with self.storage.conn: self.storage.conn.execute('pragma user_version=2')
        again = Storage(self.path)
        try:
            self.assertEqual(again.conn.execute('pragma user_version').fetchone()[0],10)
            self.assertEqual(again.count_turns(c),1)
            self.assertEqual(PersonalVocabulary(again,self.en).get(i)['skills']['recognition']['correct'],1)
            with again.conn: again.conn.execute('delete from profiles where id=?',(self.en,))
            self.assertEqual(again.conn.execute('select count(*) from vocabulary_observations').fetchone()[0],0)
        finally: again.close()

    def test_real_seed_lexicon_snapshot(self):
        path = self.path.parent/'lex.db'
        curriculum = Curriculum(ROOT/'resources/curriculum',ROOT/'resources/knowledge')
        build_lexicon(path,curriculum,ROOT/'resources/lexicon/curated.jsonl')
        lex = LearningLexicon(path)
        row = lex.candidates('en','A1',limit=1)[0]
        v = self.v.save(lex,row['id'])
        self.assertEqual(v['source_payload'],row)
        self.assertEqual(self.v.save(lex,row['id'])['id'],v['id'])
        path.unlink()
        self.assertEqual(self.v.get(v['id'])['source_payload'],row)

    def test_validation(self):
        for kwargs in ({'text':' '},{'text':'x','kind':'unknown'},{'text':'x','level':'A9'}):
            with self.assertRaises(ValueError): self.v.add(**kwargs)
        i = self.v.add('hello')['id']
        for args in (('bad','correct','x'),('recognition','bad','x'),('recognition','correct',' ')):
            with self.assertRaises(ValueError): self.v.observe(i,*args)
        self.assertEqual(self.v.history(i),[])

    def test_learning_state_filter(self):
        a=self.v.add('hello')['id']; b=self.v.add('make a decision',kind='collocation')['id']
        self.assertEqual(len(self.v.list(state='unassessed')),2)
        self.v.observe(a,'recognition','correct','understood')
        self.assertEqual([x['id'] for x in self.v.list(state='in_progress')],[a])
        self.v.observe(a,'production','correct','used correctly')
        self.assertEqual(self.v.get(a)['learning_state'],'demonstrated')
        self.assertEqual([x['id'] for x in self.v.list(state='demonstrated')],[a])
        self.assertEqual([x['id'] for x in self.v.list(state='unassessed')],[b])
        self.v.observe(a,'production','incorrect','later error')
        self.assertEqual(self.v.get(a)['learning_state'],'in_progress')
