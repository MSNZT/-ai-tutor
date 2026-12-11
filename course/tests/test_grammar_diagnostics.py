import sys
import tempfile
import unittest
from pathlib import Path
from datetime import datetime,timezone,timedelta
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from grammar_diagnostics import GrammarDiagnostic,ExposureStore

class GrammarDiagnosticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d=GrammarDiagnostic(ROOT,allow_draft=True)
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path=Path(temp.name)/"exposure.sqlite"
        self.now=datetime(2026,1,1,tzinfo=timezone.utc)
        self.store=ExposureStore(self.path,self.d,clock=lambda:self.now)
        self.oid="en.a0.grammar.01.o01"
    def test_coverage_and_private_boundary(self):
        self.assertEqual(self.d.coverage(),{"initial":134,"paired":134,"status":"draft_not_calibrated"})
        for stage in ("initial","delayed"):
            tid=self.d.task_id(self.oid,stage)
            t=self.d.public_task(tid)
            self.assertNotIn("criterion",t)
            self.assertTrue(self.d.scorer_reference(tid)["criterion"])
        self.assertNotEqual(self.d.public_task(self.d.task_id(self.oid,"initial"))["prompt"],self.d.public_task(self.d.task_id(self.oid,"delayed"))["prompt"])
    def test_exposure_resume_no_replay_and_delay(self):
        with self.assertRaisesRegex(ValueError,"initial response"):
            self.store.present("p",self.oid,"delayed")
        a=self.store.present("p",self.oid,"initial")
        self.assertTrue(a["fresh_within_ledger"])
        reopened=ExposureStore(self.path,self.d,clock=lambda:self.now)
        b=reopened.present("p",self.oid,"initial")
        self.assertEqual(a["attempt_id"],b["attempt_id"])
        self.assertFalse(b["fresh_within_ledger"])
        r=self.store.record("p",a["attempt_id"],response="I live here. We study here.",rating="demonstrated",assisted=False,reviewer="fixture")
        self.assertEqual(r["mastery_status"],"not_validated")
        self.assertTrue(r["independent_positive_candidate"])
        with self.assertRaisesRegex(ValueError,"already exposed"):
            self.store.present("p",self.oid,"initial")
        self.now+=timedelta(days=6,hours=23,minutes=59)
        with self.assertRaisesRegex(ValueError,"not due"):
            self.store.present("p",self.oid,"delayed")
        self.now+=timedelta(minutes=1)
        c=self.store.present("p",self.oid,"delayed")
        self.assertTrue(c["fresh_within_ledger"])
        r=self.store.record("p",c["attempt_id"],response="I like books. We play.",rating="demonstrated",assisted=True,reviewer="fixture")
        self.assertFalse(r["independent_positive_candidate"])
        self.assertTrue(all("response_text" not in x for x in self.store.history("p",self.oid)))
        with self.assertRaisesRegex(ValueError,"initial response"):
            self.store.present("other",self.oid,"delayed")
    def test_abandon_consumes_exposure(self):
        a=self.store.present("p",self.oid,"initial")
        with self.assertRaisesRegex(ValueError,"active diagnostic"):
            self.store.present("p","en.a0.grammar.01.o02","initial")
        self.store.abandon("p",a["attempt_id"])
        with self.assertRaisesRegex(ValueError,"already exposed"):
            self.store.present("p",self.oid,"initial")
        self.now+=timedelta(days=8)
        with self.assertRaisesRegex(ValueError,"initial response"):
            self.store.present("p",self.oid,"delayed")
    def test_cross_profile_and_pinning(self):
        a=self.store.present("p",self.oid,"initial")
        with self.assertRaisesRegex(ValueError,"Unknown or closed"):
            self.store.record("other",a["attempt_id"],response="test",rating="demonstrated",assisted=False,reviewer="fixture")
        self.assertTrue(self.store.present("other",self.oid,"initial")["fresh_within_ledger"])
        import sqlite3
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE meta SET value='old' WHERE key='version'")
        with self.assertRaisesRegex(ValueError,"pinned"):
            ExposureStore(self.path,self.d)

    def test_all_grammar_outcomes_paired(self):
        for o in self.d.package.outcomes(domain="grammar"):
            initial=self.d.task_id(o["id"],"initial")
            delayed=self.d.task_id(o["id"],"delayed")
            self.assertNotEqual(initial,delayed)
            self.assertEqual(self.d.public_task(delayed)["outcome_id"],o["id"])
            self.assertEqual(self.d.scorer_reference(delayed)["outcome_id"],o["id"])
