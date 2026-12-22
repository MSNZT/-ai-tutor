"""Automatic lexical catch-up: scoped, bounded, and not a mastery award."""
import sys
import tempfile
import unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from course_session import CourseSession
from guided_lexical_catchup import LexicalCatchup,eligible_order,lexical_coverage
from guided_test_fixtures import complete_step_fixture,positive_judge
from test_a1_session_flow import RESPONSES

class CatchupOrderingTests(unittest.TestCase):
    def test_unseen_then_oldest_and_cooldown(self):
        now=datetime(2026,1,3,tzinfo=timezone.utc)
        cards=[(None,{"id":x},None) for x in ("recent","old","unseen","manual")]
        cards[-1]=(None,{"id":"manual"},now.isoformat())
        history={"recent":(now-timedelta(hours=2)).isoformat(),
                 "old":(now-timedelta(days=2)).isoformat()}
        self.assertEqual([p["id"] for _,p in eligible_order(cards,history,now)],
                         ["unseen","old"])

    def test_preferred_fresh_pack_does_not_override_cooldown_or_repeat_first(self):
        now=datetime(2026,1,3,tzinfo=timezone.utc)
        cards=[(None,{"id":x},None) for x in ("extra","preferred","skipped","recent")]
        history={"skipped":(now-timedelta(days=2)).isoformat(),
                 "recent":(now-timedelta(hours=2)).isoformat()}
        self.assertEqual([p["id"] for _,p in eligible_order(cards,history,now,
                         preferred={"preferred","skipped","recent"})],
                         ["preferred","extra","skipped"])

class CatchupIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"test.sqlite"
        self.now=datetime(2026,1,1,tzinfo=timezone.utc)
        self.session=self.reopen()

    def reopen(self):
        return CourseSession(self.path,ROOT,allow_draft=True,clock=lambda:self.now)

    def finish_phase(self,profile="p"):
        p=self.session.guided_planner(profile,"A1","a1.phase.01")
        while p.next()["action"]=="guided_step":
            step=p.next()["step"]
            if step["kind"]=="conversation":
                turns=[]
                for cue,answer in zip(step["cues"],RESPONSES[step["id"]]):
                    turns.extend(({"role":"interlocutor","text":cue},
                                  {"role":"learner","text":answer,"confirmed":True}))
                self.assertTrue(p.observe_conversation(step["id"],turns=turns,evaluate=positive_judge)["accepted"])
            else:
                complete_step_fixture(self,p,step)
        return p

    def test_not_eligible_on_first_phase_or_wrong_boundary(self):
        p=self.session.guided_planner("p","A1","a1.phase.01")
        lesson=p.next()["lesson"]["id"]
        c=LexicalCatchup(p)
        self.assertIsNone(c.claim(lesson))
        self.assertIsNone(c.claim(None))
        self.assertIsNone(c.claim("not_a_lesson"))

    def test_claim_persists_without_credit_and_acknowledgement_is_real_exposure(self):
        self.finish_phase()
        p=self.session.guided_planner("p","A1","a1.phase.02")
        lesson=p.next()["lesson"]["id"]
        before=p.completed()
        manager,pack=LexicalCatchup(p).claim(lesson)
        self.assertEqual(manager.planner.plan.phase,"a1.phase.01")
        self.assertEqual(manager.exposures(),[])
        self.assertEqual(p.completed(),before)
        self.assertEqual(self.session.practice.history("p"),[])
        self.assertIsNone(LexicalCatchup(self.reopen().guided_planner("p","A1","a1.phase.02")).claim(lesson))
        self.assertTrue(manager.presented(pack["lesson"]))
        self.assertTrue(manager.resolve(pack["lesson"],"acknowledged"))
        ids={r["target"] for r in manager.exposures()}
        self.assertEqual(ids,{i["target"] for i in pack["items"]})
        coverage=lexical_coverage(self.session.practice.course,ids)
        self.assertEqual(coverage["A1"]["introduced_senses"],len(ids))
        self.assertEqual(coverage["A1"]["not_observed_senses"],1024-len(ids))
        self.assertFalse(coverage["A1"]["independent_mastery_established"])
        other=self.session.guided_planner("other","A1","a1.phase.01")
        self.assertIsNone(LexicalCatchup(other).claim(other.next()["lesson"]["id"]))
        self.session.delete_profile("p")
        with self.session.practice._connection() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM guided_lexical_catchup_offers").fetchone()[0],0)

    def test_skip_remains_in_library_but_cannot_be_reoffered_immediately(self):
        self.finish_phase()
        p=self.session.guided_planner("p","A1","a1.phase.02")
        lesson=p.next()["lesson"]["id"]
        manager,pack=LexicalCatchup(p).claim(lesson)
        self.assertTrue(manager.resolve(pack["lesson"],"skipped"))
        self.assertEqual(manager.exposures(),[])
        self.assertIn(pack["id"],{x["id"] for x in manager.choices()})
        self.assertIsNone(LexicalCatchup(p).claim(lesson))
