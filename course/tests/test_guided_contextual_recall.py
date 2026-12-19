"""Delayed retrieval evidence is distinct from exposure and free production."""
import sys
import tempfile
import unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from course_session import CourseSession
from guided_contextual_recall import ContextualRecall,select_due,recall_snapshot
from guided_lexical_catchup import LexicalCatchup
from guided_lexical_packs import GuidedLexicalPacks
from guided_test_fixtures import complete_step_fixture,positive_judge
from test_a1_session_flow import RESPONSES

class DelayedScheduleTests(unittest.TestCase):
    def test_intervals_skip_and_repair(self):
        origin=datetime(2026,1,1,tzinfo=timezone.utc)
        now=origin+timedelta(days=1)
        exposure={"a":origin.isoformat()}
        self.assertIsNone(select_due(exposure,{},now-timedelta(seconds=1)))
        self.assertEqual(select_due(exposure,{},now),"a")
        row={"presented_at":now.isoformat(),"completed_at":now.isoformat(),"result":"recalled"}
        self.assertIsNone(select_due(exposure,{"a":[row]},now+timedelta(days=2)))
        self.assertEqual(select_due(exposure,{"a":[row]},now+timedelta(days=3)),"a")
        for status in ("skipped","not_confirmed",None):
            changed=dict(row,result=status,completed_at=None if status is None else now.isoformat())
            self.assertIsNone(select_due(exposure,{"a":[changed]},now))
            self.assertEqual(select_due(exposure,{"a":[changed]},now+timedelta(days=1)),"a")

class ContextualRecallTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"test.sqlite"
        self.now=datetime(2026,1,1,tzinfo=timezone.utc)
        self.session=self.reopen()
        self.planner=self.session.guided_planner("p","A1","a1.phase.01")
        self.first=self.planner.next()["lesson"]["id"]
        self.pack_manager=GuidedLexicalPacks(self.planner)

    def reopen(self):
        return CourseSession(self.path,ROOT,allow_draft=True,
                             capabilities=("written_response",),clock=lambda:self.now)

    def finish_first_lesson(self):
        while self.planner.next()["lesson"]["id"]==self.first:
            step=self.planner.next()["step"]
            if step["kind"]=="conversation":
                turns=[]
                for cue,answer in zip(step["cues"],RESPONSES[step["id"]]):
                    turns.extend(({"role":"interlocutor","text":cue},
                                  {"role":"learner","text":answer,"confirmed":True}))
                self.assertTrue(self.planner.observe_conversation(step["id"],turns=turns,evaluate=positive_judge)["accepted"])
            else:
                complete_step_fixture(self,self.planner,step)
        return self.planner.next()["lesson"]["id"]

    def test_acknowledged_delayed_only_and_shared_budget(self):
        pack=self.pack_manager.offer(self.first)
        self.assertIsNotNone(pack)
        manager=ContextualRecall(LexicalCatchup(self.planner))
        self.assertIsNone(manager.offer(self.first))
        self.assertTrue(self.pack_manager.presented(self.first))
        self.assertTrue(self.pack_manager.resolve(self.first,"acknowledged"))
        lesson=self.finish_first_lesson()
        self.assertIsNone(manager.offer(lesson))
        self.now+=timedelta(days=1)
        card=manager.offer(lesson)
        self.assertIsNotNone(card)
        self.assertEqual(set(card),{"opening","task","prompt"})
        self.assertIsNone(LexicalCatchup(self.planner).claim(lesson))
        reopened=self.reopen()
        restored=ContextualRecall(LexicalCatchup(reopened.guided_planner("p","A1","a1.phase.01")))
        self.assertEqual(restored.offer(lesson),card)
        before=self.planner.completed()
        key=next(k for k in self.session.practice.course.review_keys if k["task_id"]==card["task"])
        self.assertEqual(restored.resolve(lesson,"not-current",answer=key["reference"])["status"],"stale")
        self.assertEqual(restored.resolve(lesson,card["task"],answer="")["status"],"invalid_input")
        self.assertEqual(restored.resolve(lesson,card["task"],answer=key["reference"])["status"],"recalled")
        self.assertIsNone(restored.offer(lesson))
        self.assertEqual(self.planner.completed(),before)
        self.assertEqual(self.session.practice.history("p"),[])
        snapshot=recall_snapshot(self.session.practice,"p")
        self.assertEqual(len(snapshot),1)
        self.assertFalse(snapshot[0]["independent_mastery"])
        self.assertNotIn("reference",snapshot[0])
        self.assertEqual(recall_snapshot(self.session.practice,"other"),[])
        self.session.delete_profile("p")
        self.assertEqual(recall_snapshot(self.session.practice,"p"),[])

    def test_skip_does_not_reveal_reference_or_record_a_failure(self):
        self.assertTrue(self.pack_manager.presented(self.first))
        self.assertTrue(self.pack_manager.resolve(self.first,"acknowledged"))
        lesson=self.finish_first_lesson()
        self.now+=timedelta(days=1)
        manager=ContextualRecall(LexicalCatchup(self.planner))
        card=manager.offer(lesson)
        self.assertEqual(manager.resolve(lesson,card["task"],skip=True),{"status":"skipped"})
        self.assertEqual(recall_snapshot(self.session.practice,"p")[0]["result"],"skipped")

    def test_other_expression_is_not_target_evidence(self):
        self.assertTrue(self.pack_manager.presented(self.first))
        self.assertTrue(self.pack_manager.resolve(self.first,"acknowledged"))
        lesson=self.finish_first_lesson()
        self.now+=timedelta(days=1)
        manager=ContextualRecall(LexicalCatchup(self.planner))
        card=manager.offer(lesson)
        result=manager.resolve(lesson,card["task"],answer="another expression")
        self.assertEqual(result["status"],"not_confirmed")
        self.assertIn("reference",result)
        self.assertEqual(recall_snapshot(self.session.practice,"p")[0]["result"],"not_confirmed")
