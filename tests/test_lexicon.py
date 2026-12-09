import json
from pathlib import Path
import tempfile
import unittest
from ai_tutor.tutor.curriculum import Curriculum
from ai_tutor.tutor.dictionary import Dictionary, build_dictionary
from ai_tutor.tutor.lexicon import LearningLexicon, build_lexicon, recommend_level, corpus_rows

ROOT=Path(__file__).resolve().parents[1]
HEADER='word\ttag\tlevel_freq@a1\tlevel_freq@a2\tlevel_freq@b1\tlevel_freq@b2\tlevel_freq@c1\ttotal_freq@total\n'

class LexiconTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.root=Path(tmp.name)
        self.db=self.root/'learning.db'; self.seed=ROOT/'resources/lexicon/curated.jsonl'
        self.course=Curriculum(ROOT/'resources/curriculum',ROOT/'resources/knowledge')
        self.en=self.root/'en.tsv'; self.es=self.root/'es.tsv'
        self.en.write_text(HEADER+'run\tVB\t1\t20\t50\t10\t0\t30\nrun\tNN\t0\t0\t2\t8\t10\t5\nmake a decision\tVB\t0\t4\t20\t30\t20\t15\n',encoding='utf-8')
        self.es.write_text(HEADER+'café\tNC\t50\t40\t10\t5\t0\t30\n',encoding='utf-8')
    def build(self, corpora=None):
        build_lexicon(self.db,self.course,self.seed,corpora); return LearningLexicon(self.db)
    def test_seed_and_block(self):
        lex=self.build(); self.assertEqual(sum(r[3] for r in lex.stats()),749)
        rows=lex.for_block('en.greetings'); self.assertTrue(any(x['text']=="How's it going?" for x in rows))
        self.assertTrue(all(x['language']=='en' for x in rows)); self.assertEqual(lex.for_block('en.greetings',0),[])
        for lang in ('en','es'):
            for level in ('A0','A1','A2','B1','B2','C1'): self.assertTrue(lex.candidates(lang,level))
    def test_distinct_senses(self):
        lex=self.build(); rows=[x for x in lex.lookup('RUN','en') if x['source']=='curated']
        self.assertEqual({x['sense'] for x in rows},{'manage','move on foot','execute'})
        self.assertEqual(len({x['id'] for x in rows}),3)
        self.assertEqual(lex.lookup('run','es'),[])
        self.assertEqual(rows[0],lex.get(rows[0]['id']))
    def test_corpus(self):
        lex=self.build({'en':self.en,'es':self.es}); rows=[x for x in lex.lookup('run','en') if x['source']=='EFLLex']
        self.assertEqual({x['pos'] for x in rows},{'VB','NN'}); self.assertEqual({x['level'] for x in rows},{'A2','B1'})
        self.assertEqual(lex.lookup('CAFE\u0301','es')[0]['text'],'café')
        self.assertTrue(any(x['kind']=='multiword' for x in lex.lookup('make a decision','en')))
        self.assertEqual(sum(r[3] for r in lex.stats()),753)
        self.assertIsNone(recommend_level([0]*5)); self.assertEqual(recommend_level([1,0,20,0,0]),'B1')
    def test_atomic_bad_corpus(self):
        lex=self.build(); old=self.db.read_bytes(); self.en.write_text('broken\n',encoding='utf-8')
        with self.assertRaises(ValueError): self.build({'en':self.en})
        self.assertEqual(old,self.db.read_bytes())
    def test_bad_values(self):
        self.en.write_text(HEADER+'run\tVB\tnan\t0\t0\t0\t0\t0\n',encoding='utf-8')
        with self.assertRaises(ValueError): list(corpus_rows(self.en,'en'))
    def test_skip_invalid_is_explicit_and_warns(self):
        self.es.write_text(HEADER+'café\tNC\t50\t40\t10\t5\t0\t30\n'
                           +'\tNC\t1\t2\t3\t4\t5\t6\n'
                           +'perro\tNC\t1\t2\t3\t4\t5\t6\n',encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'empty word'):
            list(corpus_rows(self.es,'es'))
        with self.assertWarnsRegex(RuntimeWarning, 'invalid row 3: empty word'):
            rows=list(corpus_rows(self.es,'es',skip_invalid=True))
        self.assertEqual([r['text'] for r in rows],['café','perro'])
    def test_skip_invalid_does_not_skip_multiline_record(self):
        self.es.write_text(HEADER+'"broken\nperro\tNC\t1\t2\t3\t4\t5\t6\n',encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'invalid row 2-3'):
            list(corpus_rows(self.es,'es',skip_invalid=True))
    def test_dictionary_reference(self):
        lex=self.build(); dictionary=self.root/'dictionary.db'; source=self.root/'dictionary.jsonl'
        source.write_text(json.dumps({'lang_code':'en','word':'run','pos':'verb','senses':[{'glosses':['move fast']} ]})+'\n'+json.dumps({'lang_code':'es','word':'correr','pos':'verb','senses':[{'glosses':['run']}]})+'\n',encoding='utf-8')
        build_dictionary(source,dictionary); before=dictionary.read_bytes()
        row=lex.lookup('run','en')[0]; ref=lex.reference(row['id'],Dictionary(dictionary))
        self.assertEqual(ref['entry'],row); self.assertEqual(ref['dictionary_candidates'][0]['word'],'run')
        self.assertEqual(before,dictionary.read_bytes())
    def test_ids_stable_and_protection(self):
        lex=self.build(); ids=[r['id'] for r in lex.lookup('run','en')]; lex=self.build({'en':self.en,'es':self.es})
        self.assertTrue(set(ids)<={r['id'] for r in lex.lookup('run','en')})
        with self.assertRaises(ValueError): build_lexicon(self.root/'tutor.db',self.course,self.seed)
