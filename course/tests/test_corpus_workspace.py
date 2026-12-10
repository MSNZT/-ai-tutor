import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from corpus_workspace import build_queue,file_digest

class CorpusWorkspaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=CoursePackage(ROOT,allow_draft=True)
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lex=Path(tmp.name)/"lex.db"
        self.dic=Path(tmp.name)/"dict.db"
        with sqlite3.connect(self.lex) as db:
            db.execute("create table entries(id text,language text,source text,level text,total real,lookup_key text,payload text)")
            for i,(word,tag,level,freq) in enumerate([("address","NN","A1",100),("zebra","NN","A1",90),("zebra","NN","A1",80),("quartz","NN","B1",80),("unmatched","NN","B1",70),("London","NNP","A1",60)]):
                f={l:(freq if l==level else 0) for l in ("A1","A2","B1","B2","C1")}
                db.execute("insert into entries values(?,?,?,?,?,?,?)",(str(i),"en","EFLLex",level,freq,word,json.dumps({"text":word,"pos":tag,"frequencies":f})))
        with sqlite3.connect(self.dic) as db:
            db.execute("create table entries(id integer primary key,language text,lookup_key text,word text,pos text,payload text)")
            for word,gloss in [("address","location for mail"),("zebra","a striped African equid"),("quartz","a mineral")]:
                payload={"senses":[{"glosses":[gloss]},{"glosses":["old sense"],"tags":["obsolete"]},{"glosses":["inflected"],"form_of":[{"word":word}]}]}
                db.execute("insert into entries(language,lookup_key,word,pos,payload) values(?,?,?,?,?)",("en",word,word,"noun",json.dumps(payload)))
    def test_read_only_and_pairing(self):
        before=(file_digest(self.lex),file_digest(self.dic))
        q=build_queue(self.lex,self.dic,self.course,per_level=10)
        self.assertEqual([x["expression"] for x in q["candidates"]],["zebra","quartz"])
        self.assertEqual(q["stats"]["A1"]["existing_form_skipped"],1)
        self.assertEqual(q["stats"]["B1"]["no_dictionary_sense"],1)
        self.assertTrue(all(len(x["dictionary_candidates"])==1 for x in q["candidates"]))
        self.assertTrue(all(x["goal_candidates"] for x in q["candidates"]))
        self.assertEqual(before,(file_digest(self.lex),file_digest(self.dic)))
        self.assertEqual(q,build_queue(self.lex,self.dic,self.course,per_level=10))
    def test_existing_forms_are_candidates_not_equivalence(self):
        q=build_queue(self.lex,self.dic,self.course,per_level=1,include_existing_forms=True)
        a=q["candidates"][0]
        self.assertEqual(a["expression"],"address")
        self.assertEqual(len(a["exact_form_candidate_sense_ids"]),3)
        self.assertEqual(a["status"],"needs_sense_theme_level_review")
        self.assertEqual(q["stats"]["A1"]["selected"],1)
    def test_missing_database_does_not_create_file(self):
        self.dic.unlink()
        with self.assertRaises(FileNotFoundError):
            build_queue(self.lex,self.dic,self.course)
        self.assertFalse(self.dic.exists())
