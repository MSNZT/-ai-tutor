import gzip
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from ai_tutor.tutor.dictionary import Dictionary, build_dictionary, lexical_query
from ai_tutor.tutor.knowledge import KnowledgeBase


class DictionaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'fixture.jsonl.gz'
        self.db = self.root / 'data/dictionary.db'
        rows = [
            {'lang_code':'en','word':'book','pos':'noun','senses':[{'glosses':['A written work.']}], 'translations':[{'code':'ru','word':'книга','sense':'written work'}], 'sounds':[{'ipa':'/bʊk/'}]},
            {'lang_code':'es','word':'libro','pos':'noun','senses':[{'glosses':['book'],'tags':['masculine']}]},
            {'lang_code':'es','word':'libros','pos':'noun','senses':[{'glosses':['plural of libro'],'form_of':[{'word':'libro'}],'tags':['plural']}]},
            {'lang_code':'fr','word':'book','pos':'noun','senses':[{'glosses':['foreign entry']}]},
        ]
        with gzip.open(self.source,'wt',encoding='utf-8') as f:
            for row in rows: f.write(json.dumps(row)+'\n')
        self.assertEqual(build_dictionary(self.source,self.db),{'en':1,'es':2})
        self.dictionary=Dictionary(self.db)

    def test_exact_and_language(self):
        self.assertEqual(self.dictionary.lookup('BOOK','en')[0]['word'],'book')
        self.assertEqual(self.dictionary.lookup('book','es'),[])
        self.assertEqual(self.dictionary.lookup('book','fr'),[])
        self.assertEqual(self.dictionary.lookup('boo','en'),[])

    def test_metadata(self):
        item=self.dictionary.lookup('book','en')[0]
        self.assertEqual(item['translations_ru'][0]['word'],'книга')
        self.assertEqual(item['sounds'][0]['ipa'],'/bʊk/')
        self.assertIn('en.wiktionary.org/wiki/book',item['source'])
        self.assertIn('form_of: libro',self.dictionary.reference('libros','es'))
        self.assertIn('книга (written work)',self.dictionary.reference('book','en'))

    def test_intent(self):
        self.assertEqual(lexical_query('Что означает «book»?'),'book')
        self.assertEqual(lexical_query('Как переводится what’s up?'),'what’s up')
        self.assertEqual(lexical_query('What does book mean?'),'book')
        self.assertIsNone(lexical_query('I fine'))
        self.assertIsNone(lexical_query('Почему нельзя сказать I am agree?'))

    def test_atomic(self):
        before=self.db.read_bytes()
        with gzip.open(self.source,'wt') as f: f.write('broken json\n')
        with self.assertRaises(ValueError): build_dictionary(self.source,self.db)
        self.assertEqual(before,self.db.read_bytes())

    def test_integration(self):
        path=self.root/'resources/knowledge'; path.mkdir(parents=True)
        original=Path(__file__).resolve().parents[1]/'resources/knowledge'
        for lang in ('en','es'): shutil.copy(original/f'{lang}.json',path)
        kb=KnowledgeBase(path)
        self.assertIn('A written work.',kb.search('Что означает book?','en'))
        self.assertIn('Rule [gustar]',kb.search('Me gusta los libros','es'))
        self.assertNotIn('Dictionary reference',kb.search('Me gusta los libros','es'))
        self.assertNotIn('Dictionary reference',kb.search('Что означает book?','es'))
        self.db.unlink()
        self.assertIn('Rule [gustar]',kb.search('Me gusta los libros','es'))

    def test_bounded(self):
        self.assertLessEqual(len(self.dictionary.reference('book','en')),1400)
        self.assertEqual(self.dictionary.reference('book','en',max_chars=10),'')
