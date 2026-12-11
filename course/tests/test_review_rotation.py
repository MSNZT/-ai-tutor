import sys
import tempfile
import unittest
from pathlib import Path
from datetime import datetime,timezone,timedelta
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse,PracticeStore

class ReviewRotationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now=datetime(2026,1,1,tzinfo=timezone.utc)
        self.s=PracticeStore(Path(tmp.name)/"p.sqlite",self.course,clock=lambda:self.now)
    def answer(self,a,rating="demonstrated"):
        self.s.record("p",a["attempt_id"],response="fixture",rating=rating,assisted=False,reviewer="fixture",notes="fixture")
    def initial(self,oid):
        self.s.mark_taught("p",oid)
        for t in self.course.targets[oid]["tasks"]:
            if t.get("phase")=="retention":
                self.now+=timedelta(days=1)
            a=self.s.present("p",oid)
            self.assertEqual(a["task"]["id"],t["id"])
            self.answer(a)
    def test_grammar_review_rotation_and_failed_review_does_not_restart(self):
        oid="en.a0.grammar.01.o01"
        self.initial(oid)
        self.now+=timedelta(days=1)
        a=self.s.present("p",oid)
        self.assertIn(a["task"]["phase"],("transfer","application","retention"))
        self.answer(a,"partial")
        wait=self.s.plan_target("p",oid)
        self.assertTrue(wait["initial_practice_complete"])
        self.assertEqual(wait["action"],"review_wait")
        self.now+=timedelta(days=1)
        b=self.s.present("p",oid)
        self.assertEqual(b["purpose"],"scheduled_review")
        self.assertNotEqual(a["task"]["id"],b["task"]["id"])
        self.assertTrue(b["previously_presented"])
    def test_skill_review_does_not_select_linked_second_task(self):
        oid=next(t["id"] for t in self.course.targets.values() if t["kind"]=="skill_case" and t["text_ready"] and len(t["tasks"])==3)
        self.initial(oid)
        self.now+=timedelta(days=1)
        a=self.s.present("p",oid)
        self.answer(a)
        self.now+=timedelta(days=3)
        b=self.s.present("p",oid)
        self.assertEqual({a["task"]["sequence"],b["task"]["sequence"]},{1,3})
        self.assertEqual(b["review_context"],"case_component")
        self.assertTrue(b["previously_presented"])
