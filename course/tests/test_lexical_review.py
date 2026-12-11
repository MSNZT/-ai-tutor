import sys
import tempfile
import unittest
from pathlib import Path
from datetime import datetime,timezone,timedelta
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse,PracticeStore
from grading import TextGrader
import json

class LexicalReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        cls.grader=TextGrader(cls.course)
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now=datetime(2026,1,1,tzinfo=timezone.utc)
        self.store=PracticeStore(Path(tmp.name)/"p.sqlite",self.course,clock=lambda:self.now)
        self.sid="sense.en.a0.lexis.01.o01.001"
    def record(self,p,rating="demonstrated",assisted=False):
        self.store.record("p",p["attempt_id"],response="fixture",rating=rating,assisted=assisted,reviewer="fixture",notes="synthetic test")
    def initial(self):
        self.store.mark_taught("p",self.sid)
        for _ in range(2):
            self.record(self.store.present("p",self.sid))
    def test_coverage_and_private_keys(self):
        targets={t["id"] for t in self.course.targets.values() if t["level"] in ("A0","A1","A2","B1","B2","C1") and t["sense_id"]}
        self.assertEqual(len(targets),1482)
        self.assertEqual(set(self.course.review_tasks),targets)
        for sid,t in self.course.review_tasks.items():
            self.assertNotIn("reference",t)
            self.assertEqual(self.course.public_task(sid,t["id"]),t)
            self.assertIn(t["id"],self.grader.tasks)
    def test_first_review_fresh_then_alternate_and_resume(self):
        self.initial()
        self.now+=timedelta(days=1)
        p=self.store.present("p",self.sid)
        self.assertEqual(p["task"]["id"],f"task.{self.sid}.review.1")
        self.assertFalse(p["previously_presented"])
        self.assertEqual(self.store.present("p",self.sid)["attempt_id"],p["attempt_id"])
        self.record(p)
        self.now+=timedelta(days=2)
        self.assertEqual(self.store.plan_target("p",self.sid)["action"],"review_wait")
        self.now+=timedelta(days=1)
        p=self.store.present("p",self.sid)
        self.assertEqual(p["task"]["id"],f"task.{self.sid}.production")
        self.assertTrue(p["previously_presented"])
        self.record(p,assisted=True)
        self.assertTrue(self.store.plan_target("p",self.sid)["initial_practice_complete"])
        self.now+=timedelta(days=1)
        p=self.store.present("p",self.sid)
        self.assertEqual(p["purpose"],"scheduled_review")
        self.assertEqual(p["task"]["id"],f"task.{self.sid}.review.1")
        self.assertTrue(p["previously_presented"])
        self.assertEqual(self.store.plan_target("other",self.sid)["action"],"teach")
    def test_grade_variant_correct_alternative_is_not_target_evidence(self):
        self.initial()
        self.now+=timedelta(days=1)
        p=self.store.present("p",self.sid)
        def model(system,user,schema):
            request=json.loads(user)
            self.assertEqual(request["reference"],"hello")
            return json.dumps({"verdict":"correct","target":"demonstrated","evidence":"Hi","feedback_ru":"Верно.","correction":""})
        grade=self.grader.grade_attempt(self.store,"p",p["attempt_id"],response="Hi",assisted=False,evaluate=model)
        self.assertEqual(grade["rating"],"ungraded")
        self.assertTrue(grade["recorded"])
        self.assertTrue(self.store.plan_target("p",self.sid)["initial_practice_complete"])

    def test_irregular_review_keeps_past_reference(self):
        sid="sense.en.a1.lexis.03.o02.006"
        task=self.course.review_tasks[sid]
        self.assertIn("This morning",task["prompt"])
        payload=json.loads(self.grader.request(task["id"],"ate")["user"])
        self.assertEqual(payload["reference"],"ate")
        self.assertEqual(payload["sense"]["expression"],"eat")

    def test_receptive_review_does_not_require_production(self):
        sid="sense.en.a2.lexis.03.o03.005"
        self.store.mark_taught("p",sid)
        first=self.store.present("p",sid)
        self.assertEqual(first["task"]["phase"],"recognition")
        self.record(first)
        self.now+=timedelta(days=1)
        review=self.store.present("p",sid)
        self.assertEqual(review["task"]["phase"],"recognition")
        self.assertIn("gimme",review["task"]["prompt"].lower())
        self.assertFalse(review["previously_presented"])
        self.assertEqual(len(self.course.targets[sid]["tasks"]),1)
        self.record(review)
        self.now+=timedelta(days=3)
        self.assertEqual(self.store.present("p",sid)["task"]["phase"],"recognition")

    def test_authoring_sources_match_published_banks(self):
        from lexical_review import check_authoring_sources
        from validate import load,read
        check_authoring_sources(ROOT,load(ROOT,"manifest.json"),read)
