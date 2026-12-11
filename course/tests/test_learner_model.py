import sys
import tempfile
import unittest
from pathlib import Path
from datetime import datetime,timezone,timedelta
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse,PracticeStore
from unified_diagnostics import UnifiedDiagnostic,UnifiedExposureStore
from learner_model import LearnerModel

class LearnerModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d=UnifiedDiagnostic(ROOT,allow_draft=True)
        cls.c=PracticeCourse(cls.d.package)
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.now=datetime(2026,1,1,tzinfo=timezone.utc)
        self.p=PracticeStore(self.root/"practice.sqlite",self.c,clock=lambda:self.now,retain_responses=True)
        self.s=UnifiedExposureStore(self.root/"diagnostic.sqlite",self.d,clock=lambda:self.now)
        self.m=LearnerModel(self.p,self.s)
        self.oid=next(t["id"] for t in self.c.targets.values() if t["level"]=="A0" and t["domain"]=="writing" and t["text_ready"])
    def plan(self,**kwargs):
        return self.m.next_action("p","A0","writing",started_at=self.now,**kwargs)
    def complete_practice(self):
        self.p.mark_taught("p",self.oid)
        for t in self.c.targets[self.oid]["tasks"]:
            a=self.p.present("p",self.oid)
            self.p.record("p",a["attempt_id"],response="private fixture",rating="demonstrated",assisted=False,reviewer="fixture",notes="private notes")
    def record_initial(self,rating="demonstrated",assisted=False):
        a=self.s.present("p",self.oid,"initial")
        self.s.record("p",a["attempt_id"],response="test",rating=rating,assisted=assisted,reviewer="fixture")
    def test_empty_profile_and_explicit_placement(self):
        s=self.m.snapshot("p")
        self.assertEqual(len(s["outcomes"]),371)
        self.assertEqual(len(s["levels"]),6)
        self.assertEqual(s["outcomes"][self.oid]["diagnostic"]["initial"],"not_attempted")
        self.assertIsNone(s["level_awarded"])
        self.assertEqual(self.plan()["route"],"practice")
        self.assertEqual(self.plan(placement=True)["reason"],"placement_probe")
        self.assertEqual(self.plan(placement=True,max_diagnostics=0)["route"],"practice")
    def test_completed_practice_is_not_independent_evidence(self):
        self.complete_practice()
        x=self.m.snapshot("p")["outcomes"][self.oid]
        self.assertTrue(x["practice"]["all_initial_complete"])
        self.assertFalse(x["diagnostic"]["initial_positive_candidate"])
        self.assertNotIn("private fixture",str(x))
        self.assertNotIn("private notes",str(x))
        self.assertEqual(self.plan()["reason"],"practice_completed_independent_check")
        self.assertFalse(self.m.snapshot("other")["outcomes"][self.oid]["practice"]["all_initial_complete"])
    def test_independent_delay_budget_and_no_auto_award(self):
        self.record_initial()
        s=self.m.snapshot("p")["outcomes"][self.oid]
        self.assertTrue(s["diagnostic"]["initial_positive_candidate"])
        self.assertFalse(s["practice"]["all_initial_complete"])
        self.assertFalse(s["diagnostic"]["delayed_due"])
        self.assertEqual(self.plan(placement=True,max_diagnostics=1)["route"],"practice")
        self.now+=timedelta(days=7)
        a=self.plan()
        self.assertEqual((a["outcome"],a["stage"]),(self.oid,"delayed"))
        b=self.s.present("p",self.oid,"delayed")
        self.s.record("p",b["attempt_id"],response="new",rating="demonstrated",assisted=False,reviewer="fixture")
        x=self.m.snapshot("p")
        self.assertTrue(x["outcomes"][self.oid]["diagnostic"]["paired_positive_candidate"])
        self.assertEqual(x["mastery_status"],"not_validated")
        self.assertIsNone(x["level_awarded"])
    def test_assisted_or_failed_is_not_positive_and_attention(self):
        self.record_initial(rating="partial")
        x=self.m.snapshot("p")["outcomes"][self.oid]
        self.assertFalse(x["diagnostic"]["initial_positive_candidate"])
        self.assertTrue(x["needs_attention"])
        self.assertEqual(x["diagnostic"]["initial"],"partial")
    def test_active_attempts_do_not_silently_compete(self):
        self.p.mark_taught("p",self.oid)
        self.p.present("p",self.oid)
        self.assertEqual(self.plan()["action"],"resume")
        a=self.s.present("p",self.oid,"initial")
        self.assertEqual(self.plan()["action"],"resolve_active_attempts")
        self.s.abandon("p",a["attempt_id"])
        self.assertEqual(self.plan()["action"],"resume")
