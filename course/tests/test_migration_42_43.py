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
from migration_42_43 import migrate,compatibility,sha,TOP_DATA,DATA_DIRS,FROM_VERSION,TO_VERSION

class MigrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root=Path(tmp.name)
        cls.old=cls.root/"old"
        cls.new=cls.root/"new"
        cls.old.mkdir()
        cls.new.mkdir()
        # Synthetic navigation-only pair; exercise the historical migration
        # protocol even after the active course moves to later content versions.
        for p in TOP_DATA:
            for dest in (cls.old,cls.new):
                shutil.copyfile(ROOT/p,dest/p)
        for folder in DATA_DIRS:
            for dest in (cls.old,cls.new):
                shutil.copytree(ROOT/folder,dest/folder)
        shutil.copyfile(ROOT/"trajectory.json",cls.new/"trajectory.json")
        manifest=json.loads((ROOT/"manifest.json").read_bytes())
        manifest["version"]=TO_VERSION
        (cls.new/"manifest.json").write_text(json.dumps(manifest),encoding="utf-8")
        manifest.pop("trajectory")
        manifest["version"]=FROM_VERSION
        (cls.old/"manifest.json").write_text(json.dumps(manifest),encoding="utf-8")
        cls.now=datetime(2026,1,1,tzinfo=timezone.utc)
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir=Path(tmp.name)
        self.src=self.dir/"source.sqlite"
        self.dst=self.dir/"dest.sqlite"
        self.s=CourseSession(self.src,self.new,allow_draft=True,clock=lambda:self.now)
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
        report=migrate(self.src,self.dst,self.old,self.new)
        self.assertEqual(report["preserved_rows"]["practice_attempts"],1)
        self.assertEqual(before,sha(self.src))
        new=CourseSession(self.dst,self.new,allow_draft=True,clock=lambda:self.now)
        self.assertEqual(new.practice.history("p")[0]["rating"],"demonstrated")
        self.assertEqual(new.practice.plan_target("p",self.oid)["action"],"practice")
        with self.assertRaisesRegex(ValueError,"unused destination"):
            migrate(self.src,self.dst,self.old,self.new)
    def test_wrong_version_and_active_attempt_fail_closed(self):
        with self.assertRaisesRegex(ValueError,"not pinned"):
            migrate(self.src,self.dst,self.old,self.new)
        self.assertFalse(self.dst.exists())
        self.s.practice.present("p",self.oid)
        self.pin_old()
        with self.assertRaisesRegex(ValueError,"active attempts"):
            migrate(self.src,self.dst,self.old,self.new)
        self.assertFalse(self.dst.exists())
    def test_modified_evidence_rejected(self):
        path=self.old/"outcomes.json"
        raw=path.read_bytes()
        try:
            path.write_bytes(raw+b" ")
            with self.assertRaisesRegex(ValueError,"evidence files changed"):
                compatibility(self.old,self.new)
        finally:
            path.write_bytes(raw)
