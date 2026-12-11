import sys
import tempfile
import unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse,PracticeStore

class LearningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path=Path(temp.name)/"learner.sqlite"
        self.time=datetime(2026,1,1,tzinfo=timezone.utc)
        self.store=PracticeStore(self.path,self.course,clock=lambda:self.time)
        self.target="en.a0.grammar.01.o01"
    def advance(self,days):
        self.time+=timedelta(days=days)
    def answer(self,p,rating="demonstrated",assisted=False):
        return self.store.record("p",p["attempt_id"],response="fixture response",rating=rating,assisted=assisted,reviewer="fixture",notes="synthetic test only")
    def test_teaching_and_delayed_practice_no_repeat(self):
        self.assertEqual(self.store.plan_target("p",self.target)["action"],"teach")
        self.store.mark_taught("p",self.target)
        for phase in ("recognition","controlled","contrast","transfer","application"):
            p=self.store.present("p",self.target)
            self.assertEqual(p["task"]["phase"],phase)
            self.assertFalse(p["previously_presented"])
            self.answer(p)
        wait=self.store.plan_target("p",self.target)
        self.assertEqual(wait["action"],"review_wait")
        self.assertEqual(wait["reason"],"minimum_retention_interval")
        self.assertFalse(wait["initial_practice_complete"])
        with self.assertRaisesRegex(ValueError,"No task ready"):
            self.store.present("p",self.target)
        self.advance(1)
        p=self.store.present("p",self.target)
        self.assertEqual(p["task"]["phase"],"retention")
        self.assertEqual(p["purpose"],"delayed_practice")
        self.assertEqual(self.answer(p)["mastery_status"],"not_validated")
        self.assertTrue(self.store.plan_target("p",self.target)["initial_practice_complete"])
        self.advance(1)
        p=self.store.present("p",self.target)
        self.assertEqual(p["purpose"],"scheduled_review")
        self.assertTrue(p["previously_presented"])
        self.answer(p)
        self.advance(2)
        self.assertEqual(self.store.plan_target("p",self.target)["action"],"review_wait")
        self.advance(1)
        self.assertEqual(self.store.plan_target("p",self.target)["action"],"review_due")
    def test_assisted_not_success_and_cooldown(self):
        self.store.mark_taught("p",self.target)
        p=self.store.present("p",self.target)
        self.answer(p,assisted=True)
        wait=self.store.plan_target("p",self.target)
        self.assertEqual(wait["reason"],"avoid_immediate_repetition")
        other=self.store.plan("p","A0","grammar")
        self.assertNotEqual(other["target"],self.target)
        self.advance(1)
        retry=self.store.present("p",self.target)
        self.assertEqual(retry["task"]["id"],p["task"]["id"])
        self.assertEqual(retry["purpose"],"retry_practice")
        self.assertTrue(retry["previously_presented"])
    def test_resume_and_profile_isolation(self):
        self.store.mark_taught("p",self.target)
        p=self.store.present("p",self.target)
        resumed=PracticeStore(self.path,self.course,clock=lambda:self.time)
        self.assertEqual(resumed.present("p",self.target)["attempt_id"],p["attempt_id"])
        self.assertEqual(resumed.plan_target("other",self.target)["action"],"teach")
        with self.assertRaises(KeyError):
            resumed.record("other",p["attempt_id"],response="x",rating="demonstrated",assisted=False,reviewer="fixture",notes="fixture")
        self.answer(p)
        with self.assertRaisesRegex(ValueError,"already completed"):
            self.answer(p)
        row=self.store.history("p")[0]
        self.assertIsNone(row["response_text"])
        self.assertEqual(len(row["response_sha256"]),64)
    def test_lexical_per_sense_and_receptive_first(self):
        target=next(t for t in self.course.targets.values() if t["sense_id"] and len(t["tasks"])==1)
        sid=target["id"]
        teach=self.store.plan_target("p",sid)
        self.assertEqual(len(teach["lesson"]["senses"]),1)
        self.assertEqual(teach["lesson"]["senses"][0]["id"],sid)
        self.store.mark_taught("p",sid)
        p=self.store.present("p",sid)
        self.assertEqual(p["task"]["phase"],"recognition")
        self.answer(p)
        self.assertTrue(self.store.plan_target("p",sid)["initial_practice_complete"])
        self.assertEqual(self.store.plan_target("p",target["outcome_id"])["reason"],"lexical_sense_practice_incomplete")
    def test_no_voice_credit_from_text(self):
        a=self.store.plan_target("p","en.a0.listening.01.o01")
        self.assertEqual(a["action"],"blocked")
        self.assertEqual(a["reason"],"requires_audio_or_speech_runtime")
        with self.assertRaisesRegex(ValueError,"No task ready"):
            self.store.present("p","en.a0.listening.01.o01")
    def test_store_revision_pin_and_delete(self):
        self.store.mark_taught("p",self.target)
        p=self.store.present("p",self.target)
        self.answer(p)
        self.store.delete_profile("p")
        self.assertEqual(self.store.history("p"),[])
        self.assertEqual(self.store.plan_target("p",self.target)["action"],"teach")
        with self.store._connection() as db:
            db.execute("UPDATE meta SET value='old' WHERE key='version'")
        with self.assertRaisesRegex(ValueError,"pinned"):
            PracticeStore(self.path,self.course)

    def test_expanded_a1_practice_and_delayed_boundary(self):
        target="en.a1.grammar.06.o01"
        self.store.mark_taught("p",target)
        for phase in ("recognition","controlled","contrast","transfer","application"):
            p=self.store.present("p",target)
            self.assertEqual(p["task"]["phase"],phase)
            self.assertFalse(p["previously_presented"])
            self.answer(p)
        self.time+=timedelta(hours=23,minutes=59)
        self.assertEqual(self.store.plan_target("p",target)["reason"],"minimum_retention_interval")
        self.time+=timedelta(minutes=1)
        p=self.store.present("p",target)
        self.assertEqual(p["task"]["phase"],"retention")
        self.assertEqual(p["purpose"],"delayed_practice")

    def test_lexical_revisit_only_after_same_profile_positive_practice(self):
        prior="sense.en.a0.lexis.03.o01.008"
        revisit="sense.en.a1.lexis.01.o01.001"
        self.assertEqual(self.store.plan_target("p",revisit)["teaching_mode"],"new")
        self.store.mark_taught("p",prior)
        for phase in ("recognition","production"):
            p=self.store.present("p",prior)
            self.assertEqual(p["task"]["phase"],phase)
            self.answer(p)
        plan=self.store.plan_target("p",revisit)
        self.assertEqual(plan["teaching_mode"],"brief_revisit")
        self.assertTrue(plan["prior_practice_observed"])
        self.assertEqual(plan["mastery_status"],"not_validated")
        self.assertEqual(self.store.plan_target("other",revisit)["teaching_mode"],"new")
        self.store.mark_taught("p",revisit)
        self.assertEqual(self.store.present("p",revisit)["task"]["phase"],"recognition")

    def test_lexical_inflection_and_polysemy_do_not_inherit_mastery(self):
        prior="sense.en.a0.lexis.03.o02.004"
        revisit="sense.en.a1.lexis.03.o02.001"
        self.store.mark_taught("p",prior)
        for _ in range(2):
            self.answer(self.store.present("p",prior))
        plan=self.store.plan_target("p",revisit)
        self.assertEqual(plan["teaching_mode"],"targeted_extension")
        self.assertEqual(plan["lexical_link"]["relation"],"inflection_revisit")
        distinct="sense.en.b2.lexis.02.o02.001"
        self.assertEqual(self.store.plan_target("p",distinct)["teaching_mode"],"distinct_sense")

    def test_cumulative_session_review_and_budgets(self):
        target="sense.en.a0.lexis.01.o01.001"
        self.store.mark_taught("p",target)
        for _ in range(2):
            self.answer(self.store.present("p",target))
        self.advance(1)
        start=self.time
        def plan():
            return self.store.plan_session("p","A1","lexis",started_at=start,max_reviews=1,max_new_targets=1)
        due=plan()
        self.assertEqual(due["target"],target)
        self.assertEqual(due["action"],"review_due")
        self.assertEqual(due["review_presentations"],0)
        first=self.store.present("p",target)
        self.assertEqual(plan()["action"],"resume")
        self.assertEqual(plan()["review_presentations"],1)
        self.answer(first)
        new=plan()
        self.assertEqual(new["action"],"teach")
        self.assertIn(".a1.",new["target"])
        self.store.mark_taught("p",new["target"])
        for _ in range(2):
            next_action=plan()
            self.assertEqual(next_action["target"],new["target"])
            self.assertEqual(next_action["new_targets_started"],1)
            self.answer(self.store.present("p",new["target"]))
        done=plan()
        self.assertEqual(done["action"],"no_ready_task")
        self.assertEqual(done["reason"],"session_budget_exhausted")
        self.assertEqual(done["review_presentations"],1)
        self.assertEqual(done["new_targets_started"],1)

    def test_session_oldest_due_first_and_profile_isolation(self):
        first="sense.en.a0.lexis.01.o01.001"
        second="sense.en.a0.lexis.01.o01.002"
        for sid in (first,second):
            self.store.mark_taught("p",sid)
            for _ in range(2):
                self.answer(self.store.present("p",sid))
            self.advance(1)
        start=self.time
        a=self.store.plan_session("p","A2","lexis",started_at=start,max_reviews=2,max_new_targets=0)
        self.assertEqual(a["target"],first)
        self.assertEqual(a["review_backlog"],2)
        self.answer(self.store.present("p",first))
        b=self.store.plan_session("p","A2","lexis",started_at=start,max_reviews=2,max_new_targets=0)
        self.assertEqual(b["target"],second)
        other=self.store.plan_session("other","A2","lexis",started_at=start,max_reviews=2,max_new_targets=0)
        self.assertEqual(other["review_backlog"],0)
        self.assertEqual(other["action"],"no_ready_task")
        with self.assertRaisesRegex(ValueError,"future"):
            self.store.plan_session("p","A2","lexis",started_at=start+timedelta(days=1))

    def test_failed_additional_review_blocks_shortcut_for_later_revisit(self):
        prior="sense.en.a0.lexis.03.o01.008"
        revisit="sense.en.a1.lexis.01.o01.001"
        self.store.mark_taught("p",prior)
        for _ in range(2):
            self.answer(self.store.present("p",prior))
        self.advance(1)
        self.answer(self.store.present("p",prior),rating="not_demonstrated")
        plan=self.store.plan_target("p",revisit)
        self.assertEqual(plan["teaching_mode"],"new")
        self.assertFalse(plan["prior_practice_observed"])

    def test_reading_transfer_uses_fresh_stimulus_in_grader(self):
        import json
        from grading import TextGrader
        oid="en.a0.reading.01.o01"
        self.store.mark_taught("p",oid)
        for i in (1,2):
            a=self.store.present("p",oid)
            self.assertEqual(a["task"]["sequence"],i)
            self.assertEqual(a["task"]["stimulus"],self.course.lesson(oid)["stimulus"])
            self.answer(a)
        a=self.store.present("p",oid)
        task=a["task"]
        self.assertEqual(task["sequence"],3)
        self.assertEqual(task["assistance"],"none")
        self.assertIn("Seat: K3",task["stimulus"])
        self.assertNotIn("criterion",task)
        request=json.loads(TextGrader(self.course).request(task["id"],"K3; 8")["user"])
        self.assertEqual(request["task"]["stimulus"],task["stimulus"])
        self.assertIn("K3",request["criterion"])
        self.answer(a)
        self.assertTrue(self.store.plan_target("p",oid)["initial_practice_complete"])
