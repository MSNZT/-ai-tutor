import sys
import json
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from course_session import CourseSession
from migration_42_43 import migrate,compatibility,sha,TOP_DATA,DATA_DIRS,FROM_VERSION

class MigrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root=Path(tmp.name)
        cls.old=cls.root/"old"
        cls.old.mkdir()
        # Reconstruct a navigation-only previous package for protocol tests.
        for p in TOP_DATA:
            shutil.copyfile(ROOT/p,cls.old/p)
        for folder in DATA_DIRS:
            shutil.copytree(ROOT/folder,cls.old/folder)
        m=json.loads((ROOT/"manifest.json").read_bytes())
        m.pop("trajectory")
        m["version"]=FROM_VERSION
        (cls.old/"manifest.json").write_text(json.dumps(m),encoding="utf-8")
        cls.now=datetime(2026,1,1,tzinfo=timezone.utc)
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir=Path(tmp.name)
        self.src=self.dir/"source.sqlite"
        self.dst=self.dir/"dest.sqlite"
        self.s=CourseSession(self.src,ROOT,allow_draft=True,clock=lambda:self.now)
        self.oid="en.a0.grammar.01.o01"
        self.s.practice.mark_taught("p",self.oid)
        p=self.s.practice.present("p",self.oid)
        self.s.practice.record("p",p["attempt_id"],response="fixture",rating="demonstrated",assisted=False,reviewer="fixture",notes="fixture")
    def pin_old(self):
        with sqlite3.connect(self.src) as db:
            db.execute("UPDATE meta SET value=? WHERE key='version'",(FROM_VERSION,))
            db.execute("UPDATE meta SET value=? WHERE key='manifest_sha256'",(sha(self.old/"manifest.json"),))
    def test_preserve_history_and_original_db(self):
        self.pin_old()
        before=sha(self.src)
        report=migrate(self.src,self.dst,self.old,ROOT)
        self.assertEqual(report["preserved_rows"]["practice_attempts"],1)
        self.assertEqual(before,sha(self.src))
        new=CourseSession(self.dst,ROOT,allow_draft=True,clock=lambda:self.now)
        self.assertEqual(new.practice.history("p")[0]["rating"],"demonstrated")
        self.assertEqual(new.practice.plan_target("p",self.oid)["action"],"practice")
        with self.assertRaisesRegex(ValueError,"unused destination"):
            migrate(self.src,self.dst,self.old,ROOT)
    def test_wrong_version_and_active_attempt_fail_closed(self):
        with self.assertRaisesRegex(ValueError,"not pinned"):
            migrate(self.src,self.dst,self.old,ROOT)
        self.assertFalse(self.dst.exists())
        self.s.practice.present("p",self.oid)
        self.pin_old()
        with self.assertRaisesRegex(ValueError,"active attempts"):
            migrate(self.src,self.dst,self.old,ROOT)
        self.assertFalse(self.dst.exists())
    def test_modified_evidence_rejected(self):
        path=self.old/"outcomes.json"
        raw=path.read_bytes()
        try:
            path.write_bytes(raw+b" ")
            with self.assertRaisesRegex(ValueError,"evidence files changed"):
                compatibility(self.old,ROOT)
        finally:
            path.write_bytes(raw)
