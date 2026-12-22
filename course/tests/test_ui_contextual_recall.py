"""Manual contextual recall shares dates with the guided opening slot."""
import sys
import tempfile
import unittest
from datetime import datetime,timezone,timedelta
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

from course_session import CourseSession
from guided_contextual_recall import ContextualRecall,recall_snapshot
from guided_lexical_catchup import LexicalCatchup
from guided_test_fixtures import complete_step_fixture
from ui_catalog import vocabulary_for_session
from ui_profiles import mutate,list_profiles
from ui_contextual_recall import action

BYE="sense.en.a0.lexis.01.o01.007"


class ContextReviewUITests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db=Path(tmp.name)/"p.sqlite"
        self.now=datetime(2026,1,1,tzinfo=timezone.utc)
        self.session=CourseSession(self.db,ROOT,allow_draft=True,
            capabilities=("written_response",),clock=lambda:self.now)
        mutate(self.session,"create",name="Learner",level="A0")
        self.profile=list_profiles(self.session)[0]
        self.planner=self.session.guided_planner(self.profile)
        self.course=self.session.practice.course
        self.task=self.course.review_tasks[BYE]
        self.reference=next(k["reference"] for k in self.course.review_keys if k["task_id"]==self.task["id"])

    def call(self,kind="next",**kwargs):
        return action(self.db,ROOT,kind,expected=self.profile,clock=lambda:self.now,**kwargs)

    def finish_greetings(self):
        while self.planner.next()["lesson"]["id"]=="greetings":
            complete_step_fixture(self,self.planner,self.planner.next()["step"])
        return self.planner.next()["lesson"]["id"]

    def snapshot(self):
        return recall_snapshot(self.session.practice,self.profile)

    def test_only_exposed_due_sense_and_resumable_attempt(self):
        self.assertIsNone(self.call()["card"])
        lesson=self.finish_greetings()
        self.assertIn(BYE,{w["id"] for w in vocabulary_for_session(self.session,self.profile)})
        self.assertEqual(self.call()["total"],1)  # direct bank Hello/Hi are excluded
        self.assertIsNone(self.call()["card"])
        self.now+=timedelta(days=1)
        first=self.call()
        card=first["card"]
        self.assertEqual(first["due"],1)
        self.assertEqual(set(card),{"id","prompt","level"})
        self.assertEqual(card["prompt"],self.task["prompt"])
        self.assertEqual(self.call()["card"],card)
        before=self.planner.completed()
        with self.assertRaises(ValueError):
            self.call("answer",token="manual/wrong",answer=self.reference)
        invalid=self.call("answer",token=card["id"],answer="Как сказать this word?")
        self.assertEqual(invalid["feedback"],{"status":"invalid_input"})
        self.assertEqual(invalid["card"],card)
        self.assertIsNone(self.snapshot()[0]["result"])
        done=self.call("answer",token=card["id"],answer=self.reference)
        self.assertEqual(done["feedback"],{"status":"recalled","reference":self.reference})
        self.assertIsNone(done["card"])
        self.assertEqual(done["due"],0)
        self.assertEqual(datetime.fromisoformat(done["next_due_at"]),self.now+timedelta(days=3))
        self.assertIsNone(ContextualRecall(LexicalCatchup(self.planner)).offer(lesson))
        with self.assertRaises(ValueError):
            self.call("skip",token=card["id"])
        self.assertEqual(self.planner.completed(),before)
        self.assertEqual(self.session.practice.history(self.profile),[])
        row=self.snapshot()[0]
        self.assertEqual(row["sense_id"],BYE)
        self.assertFalse(row["independent_mastery"])
        self.assertNotIn("reference",row)
        self.assertNotIn("answer",row)
        with self.session.practice._connection() as con:
            if con.execute("SELECT 1 FROM sqlite_master WHERE name='ui_vocab_reviews'").fetchone():
                self.assertEqual(con.execute("SELECT count(*) FROM ui_vocab_reviews").fetchone()[0],0)

    def test_auto_attempt_and_manual_skip_share_dates(self):
        lesson=self.finish_greetings()
        self.now+=timedelta(days=1)
        automatic=ContextualRecall(LexicalCatchup(self.planner))
        card=automatic.offer(lesson)
        self.assertEqual(card["task"],self.task["id"])
        self.assertIsNone(self.call()["card"])
        self.now+=timedelta(days=1)
        manual=self.call()["card"]
        self.assertEqual(self.snapshot()[0]["result"],"skipped")
        self.assertIsNone(automatic.offer(lesson))
        self.assertEqual(automatic.resolve(lesson,card["task"],answer=self.reference),{"status":"stale"})
        feedback=self.call("skip",token=manual["id"])
        self.assertEqual(feedback["feedback"],{"status":"skipped"})
        self.assertIsNone(feedback["card"])
        self.assertIsNone(self.call()["card"])
        self.now+=timedelta(days=1)
        next_card=self.call()["card"]
        self.assertNotEqual(next_card["id"],manual["id"])
        alternative=self.call("answer",token=next_card["id"],answer="another expression")
        self.assertEqual(alternative["feedback"]["status"],"not_confirmed")
        self.assertEqual(alternative["feedback"]["reference"],self.reference)

    def test_interrupted_manual_is_replaced_by_later_automatic_and_profiles_are_isolated(self):
        lesson=self.finish_greetings()
        self.now+=timedelta(days=1)
        manual=self.call()["card"]
        automatic=ContextualRecall(LexicalCatchup(self.planner))
        self.assertIsNone(automatic.offer(lesson))
        self.now+=timedelta(days=1)
        card=automatic.offer(lesson)
        self.assertEqual(card["task"],self.task["id"])
        with self.assertRaises(ValueError):
            self.call("answer",token=manual["id"],answer=self.reference)
        self.assertEqual(self.snapshot()[0]["result"],"skipped")
        mutate(self.session,"create",name="Other",level="A0")
        other=list_profiles(self.session)[0]
        with self.assertRaises(ValueError):
            self.call()
        data=action(self.db,ROOT,"next",expected=other,clock=lambda:self.now)
        self.assertIsNone(data["card"])
        self.assertEqual(data["total"],0)
        self.assertEqual(recall_snapshot(self.session.practice,other),[])
        mutate(self.session,"delete",profile_id=self.profile)
        self.assertEqual(self.snapshot(),[])


if __name__=="__main__":
    unittest.main()
