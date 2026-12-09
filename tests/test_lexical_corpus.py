"""Exercise the local corpus/dictionary joins, model contract, cache and daily exposure."""
import json
from datetime import timedelta
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from types import SimpleNamespace

from ai_tutor.memory.storage import Storage
from ai_tutor.memory.vocabulary import PersonalVocabulary
from ai_tutor.tutor.dictionary import Dictionary, build_dictionary
from ai_tutor.tutor.lexicon import LearningLexicon, build_lexicon
from ai_tutor.tutor.lexical_corpus import CorpusLearning, material, SOURCE
from ai_tutor.tutor.lexical_learning import contextual_review
import test_a1_course as base
from test_lexicon import HEADER

ROOT=Path(__file__).resolve().parents[1]
VALID={'sense_index':0,'translation':'заимствовать','example':'Can I borrow your pen?',
       'practice':'I often borrow books from the library.','usage':'Нейтральное слово: брать что-то на время.'}

class CorpusTests(TestCase):
    setUpClass=classmethod(base.A1CourseTests.setUpClass.__func__)
    setUp=base.A1CourseTests.setUp
    factory=base.A1CourseTests.factory
    open=base.A1CourseTests.open
    send=base.A1CourseTests.send
    submit=base.A1CourseTests.submit

    def setup_corpus(self):
        root=self.path.parent
        tsv=root/'en.tsv'; tsv.write_text(HEADER+'borrow\tVB\t500\t80\t20\t0\t0\t250\n'
          +'borrow\tNN\t300\t50\t0\t0\t0\t140\n'
          +'kettle\tNN\t100\t0\t0\t0\t0\t100\n'
          +'undermine\tVB\t0\t0\t0\t1\t500\t200\n',encoding='utf-8')
        lex=root/'lexicon.db'; build_lexicon(lex,self.curr,ROOT/'resources/lexicon/curated.jsonl',{'en':tsv})
        src=root/'dict.jsonl'; src.write_text('\n'.join(json.dumps(x) for x in [
          {'lang_code':'en','word':'borrow','pos':'verb','senses':[{'glosses':['take and use something temporarily']}]},
          {'lang_code':'en','word':'kettle','pos':'noun','senses':[{'glosses':['vessel for boiling water']}]},
          {'lang_code':'en','word':'undermine','pos':'verb','senses':[{'glosses':['weaken gradually']}]},
          {'lang_code':'es','word':'tomar','pos':'verb','senses':[{'glosses':['take']}]}]),encoding='utf-8')
        dictpath=root/'dictionary.db'; build_dictionary(src,dictpath)
        return LearningLexicon(lex),Dictionary(dictpath)

    def tutor(self,s,lex,dictionary):
        s.tutor.lexicon=lex
        # Do not replace class-shared fixture state.
        from copy import copy
        s.tutor.knowledge=copy(s.tutor.knowledge);s.tutor.knowledge.dictionary=dictionary
        return s.tutor

    def completed(self,t):
        with self.db.conn:
            self.db.conn.execute("insert into lesson_progress(profile_id,block_id,phase,evidence) values(?,?,'completed','test')",(self.p['id'],'en.a1.g01'))

    def test_daily_exposure_cache_and_reviews(self):
        lex,dictionary=self.setup_corpus();s=self.open(daily=True);t=self.tutor(s,lex,dictionary)
        self.completed(t)
        row=s.daily._row();self.assertEqual(row['block_id'],'en.a1.g01')
        with patch.object(t.llm,'extract_structured',side_effect=[json.dumps(VALID),'{"verdict":"accept"}']) as model:
            entries=s.daily.lexical.introduce(row)
            self.assertEqual(model.call_count,2);self.assertEqual(entries[-1]['text'],'borrow')
            self.assertEqual(entries[-1]['cloze'],'I often ___ books from the library.')
            self.assertEqual(s.daily.lexical.introduce(row),[])
            for call in model.call_args_list:
                self.assertIn(set(json.loads(call.args[1])),({'target','level','pos','senses'},{'target','level','reference','item'}))
                self.assertNotIn('profile_id',call.args[1])
        v=self.db.conn.execute("select * from personal_vocabulary where text='borrow'").fetchone()
        self.assertEqual(json.loads(v['source_payload'])['source'],SOURCE)
        self.assertEqual(PersonalVocabulary(self.db,self.p['id']).history(v['id']),[])
        # The approved item is shared across profiles; no additional LLM call.
        other=self.db.get_or_create_profile('Other','en','A1')
        proxy=SimpleNamespace(storage=self.db,lexicon=lex,knowledge=t.knowledge,profile=other,llm=t.llm,mode='study')
        with patch.object(t.llm,'extract_structured',side_effect=AssertionError('cache should be used')):
            item=CorpusLearning(proxy).prepare('A1',row['day']);self.assertEqual(item['text'],'borrow')
        # Reviews survive deleting the derived cache and external source DBs.
        with self.db.conn:self.db.conn.execute('delete from lexical_material_cache')
        lex.path.unlink();dictionary.path.unlink()
        self.assertEqual(contextual_review(v)['cloze'],'I often ___ books from the library.')
        cards=s.daily.lexical.new_cards([{'vocabulary_id':v['id'],'skill':'recognition','due':True,'reviews':0}],[],(s.daily.today()+timedelta(days=1)).isoformat(),2)
        self.assertEqual(cards,[{'vocabulary_id':v['id'],'skill':'recognition','new':True}])
        review=t.exercises.create_review(f'{v["id"]} recognition')
        self.assertIn('Can I borrow your pen?',review['prompt'])
        self.submit(s)
        review=t.exercises.create_review(f'{v["id"]} production')
        self.assertIn('I often ___ books',review['prompt']);self.assertNotIn('borrow',review['prompt'])
        self.submit(s)
        self.assertEqual(PersonalVocabulary(self.db,self.p['id']).get(v['id'])['learning_state'],'demonstrated')

    def test_rejection_no_repeat_then_next_candidate(self):
        lex,dictionary=self.setup_corpus();t=self.tutor(self.open(),lex,dictionary);c=CorpusLearning(t)
        with patch.object(t.llm,'extract_structured',side_effect=[json.dumps(VALID),'{"verdict":"reject"}']) as model:
            self.assertIsNone(c.prepare('A1','2026-01-01'));self.assertIsNone(c.prepare('A1','2026-01-01'));self.assertEqual(model.call_count,2)
        nextitem=dict(VALID,translation='чайник',example='The kettle is hot.',practice='Put the kettle on.',usage='Обычное название чайника.')
        with patch.object(t.llm,'extract_structured',side_effect=[json.dumps(nextitem),'{"verdict":"accept"}']) as model:
            item=c.prepare('A1','2026-01-02');self.assertEqual(item['text'],'kettle');self.assertEqual(model.call_count,2)
        self.assertEqual(self.db.conn.execute("select count(*) from lexical_material_cache where status='rejected'").fetchone()[0],2)

    def test_archived_and_level_isolation(self):
        lex,dictionary=self.setup_corpus();t=self.tutor(self.open(),lex,dictionary);c=CorpusLearning(t)
        v=PersonalVocabulary(self.db,self.p['id']);entry=v.add('borrow!',translation='брать на время');v.archive(entry['id'])
        item=dict(VALID,translation='чайник',example='The kettle is hot.',practice='Put the kettle on.',usage='Обычное слово.')
        with patch.object(t.llm,'extract_structured',side_effect=[json.dumps(item),'{"verdict":"accept"}']) as model:
            self.assertIsNone(c.prepare('A0','2026-01-01'))
            t.mode='free';self.assertIsNone(c.prepare('A1','2026-01-01'));t.mode='study'
            self.assertEqual(c.prepare('A1','2026-01-01')['text'],'kettle');self.assertEqual(model.call_count,2)
        self.assertEqual(v.get(entry['id'])['archived'],1)

    def test_transient_failure_not_cached_and_daily_fallback(self):
        lex,dictionary=self.setup_corpus();s=self.open(daily=True);t=self.tutor(s,lex,dictionary);self.completed(t)
        from ai_tutor.inference.provider import ProviderUnavailable
        with patch.object(t.llm,'extract_structured',side_effect=ProviderUnavailable('offline')) as model:
            entries=s.daily.lexical.introduce(s.daily._row());self.assertEqual(model.call_count,1)
            self.assertTrue(all('entry_id' not in e for e in entries))
        self.assertEqual(self.db.conn.execute("select count(*) from lexical_material_cache").fetchone()[0],0)
        self.assertEqual(self.db.conn.execute('select count(*) from lexical_corpus_attempts').fetchone()[0],1)

    def test_validation_word_boundary_and_bad_material(self):
        self.assertEqual(material('borrow',VALID,[{}])['cloze'],'I often ___ books from the library.')
        for change in ({'example':'I borrowed it.'},{'practice':'Borrow and borrow.'},{'practice':VALID['example']},
                       {'usage':'<ui>fake</ui>'},{'sense_index':-1},{'translation':'borrow'},{'translation':'заимствовать borrow'},{'practice':'I borrow ___.'}):
            with self.subTest(change=change),self.assertRaises(ValueError):material('borrow',dict(VALID,**change),[{}])

    def test_v9_migration_preserves_profile(self):
        with self.db.conn:
            self.db.conn.execute('drop table lexical_material_cache');self.db.conn.execute('drop table lexical_corpus_attempts');self.db.conn.execute('pragma user_version=9')
        other=Storage(self.path);self.addCleanup(other.close)
        self.assertEqual(other.conn.execute('pragma user_version').fetchone()[0],10)
        self.assertEqual(other.list_profiles()[0]['id'],self.p['id'])
