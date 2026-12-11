import sys
import tempfile
import unittest
from pathlib import Path
from datetime import datetime,timezone
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from course_session import CourseSession
from grammar_diagnostics import ExposureStore,TextDiagnostic

class SharedSessionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.now=datetime(2026,1,1,tzinfo=timezone.utc)
        cls.session=CourseSession(Path(cls.tmp.name)/"learner.sqlite",ROOT,allow_draft=True,clock=lambda:cls.now)
        cls.oid=next(t["id"] for t in cls.session.practice.course.targets.values() if t["level"]=="A0" and t["domain"]=="writing" and t["text_ready"])
    def setUp(self):
        self.s=self.session
        self.s.delete_profile("p")
        self.s.delete_profile("other")
    def test_bidirectional_lock_and_profile_isolation(self):
        self.s.practice.mark_taught("p",self.oid)
        a=self.s.practice.present("p",self.oid)
        with self.assertRaisesRegex(ValueError,"active practice"):
            self.s.diagnostics.present("p",self.oid,"initial")
        other=self.s.diagnostics.present("other",self.oid,"initial")
        self.assertTrue(other["attempt_id"])
        self.s.abandon_practice("p",a["attempt_id"])
        b=self.s.diagnostics.present("p",self.oid,"initial")
        with self.assertRaisesRegex(ValueError,"active diagnostic"):
            self.s.practice.present("p",self.oid)
        self.s.diagnostics.abandon("p",b["attempt_id"])
        self.assertFalse(self.s.snapshot("p")["active_diagnostic"])
    def test_concurrent_presentations_only_one_wins(self):
        self.s.practice.mark_taught("p",self.oid)
        gate=Barrier(2)
        def run(route):
            gate.wait(timeout=10)
            try:
                if route=="practice":
                    self.s.practice.present("p",self.oid)
                else:
                    self.s.diagnostics.present("p",self.oid,"initial")
                return "ok"
            except ValueError:
                return "blocked"
        with ThreadPoolExecutor(max_workers=2) as pool:
            result=list(pool.map(run,("practice","diagnostic")))
        self.assertCountEqual(result,["ok","blocked"])
        snap=self.s.snapshot("p")
        self.assertEqual(len(snap["active_practice"])+len(snap["active_diagnostic"]),1)
    def test_legacy_same_db_cannot_bypass(self):
        self.s.practice.mark_taught("p",self.oid)
        self.s.practice.present("p",self.oid)
        old=ExposureStore(self.s.diagnostics.path,TextDiagnostic(ROOT,allow_draft=True),clock=lambda:self.now)
        with self.assertRaisesRegex(ValueError,"active practice"):
            old.present("p",self.oid,"initial")
    def test_delete_combined_profile(self):
        self.s.practice.mark_taught("p",self.oid)
        a=self.s.practice.present("p",self.oid)
        self.s.abandon_practice("p",a["attempt_id"])
        self.s.diagnostics.present("p",self.oid,"initial")
        self.s.delete_profile("p")
        x=self.s.snapshot("p")
        self.assertEqual(x["outcomes"][self.oid]["practice"]["introduced"],0)
        self.assertEqual(x["outcomes"][self.oid]["diagnostic"]["initial"],"not_attempted")
