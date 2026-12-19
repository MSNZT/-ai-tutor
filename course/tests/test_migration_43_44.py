import sys
import json
import tempfile
import unittest
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from course_session import CourseSession
from migration_42_43 import sha
from migration_test_fixtures import additive_pair
from migration_43_44 import migrate,compatibility,FROM_VERSION,TO_VERSION,CHANGED_OUTCOMES

class AdditiveMigrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root=Path(tmp.name)
        cls.old=cls.root/"old"
        cls.new=cls.root/"new"
        cls.removed=additive_pair(ROOT,cls.old,cls.new,FROM_VERSION,TO_VERSION,
                                 CHANGED_OUTCOMES,85)
        cls.now=datetime(2026,1,1,tzinfo=timezone.utc)
    def test_existing_progress_preserved_new_senses_unintroduced(self):
        src=self.root/"source.sqlite"
        dst=self.root/"destination.sqlite"
        s=CourseSession(src,self.old,allow_draft=True,clock=lambda:self.now)
        oid="sense.en.a1.lexis.01.o01.001"
        s.practice.mark_taught("p",oid)
        p=s.practice.present("p",oid)
        s.practice.record("p",p["attempt_id"],response="fixture",rating="demonstrated",assisted=False,reviewer="fixture",notes="fixture")
        before=sha(src)
        result=migrate(src,dst,self.old,self.new)
        self.assertEqual(result["new_senses"],85)
        self.assertEqual(result["new_initial_tasks"],170)
        self.assertEqual(sha(src),before)
        new=CourseSession(dst,self.new,allow_draft=True,clock=lambda:self.now)
        self.assertEqual(new.practice.history("p")[0]["rating"],"demonstrated")
        self.assertEqual(new.practice.plan_target("p",next(iter(self.removed)))["action"],"teach")
    def test_nonlexical_change_rejected_even_if_valid_json(self):
        path=self.old/"trajectory.json"
        raw=path.read_bytes()
        manifest=self.old/"manifest.json"
        original=manifest.read_bytes()
        try:
            d=json.loads(raw)
            d["levels"]["A0"][0]["title"]="Changed"
            path.write_text(json.dumps(d),encoding="utf-8")
            m=json.loads(original)
            m["trajectory"]["sha256"]=sha(path)
            manifest.write_text(json.dumps(m),encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"Non-additive"):
                compatibility(self.old,self.new)
        finally:
            path.write_bytes(raw)
            manifest.write_bytes(original)
