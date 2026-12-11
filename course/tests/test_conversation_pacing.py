import sys
import tempfile
import unittest
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from course_session import CourseSession
from voice_practice import FORMATIVE_CAPABILITIES

class ConversationPacingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.now=datetime(2026,1,1,tzinfo=timezone.utc)
        cls.s=CourseSession(Path(temp.name)/"p.sqlite",ROOT,allow_draft=True,
            capabilities=("written_response",*FORMATIVE_CAPABILITIES),formative_voice=True,clock=lambda:cls.now)
    def setUp(self):
        self.s.delete_profile("p")
    def plan(self,**kwargs):
        return self.s.next_action("p","A0",started_at=self.now,max_diagnostics=0,
                                  conversation_first=True,**kwargs)
    def complete_text(self):
        a=self.plan()
        if a["action"]=="teach":
            self.s.practice.mark_taught("p",a["target"])
        p=self.s.practice.present("p",a["target"])
        self.assertEqual(p["task"]["modality"],"text")
        self.s.practice.record("p",p["attempt_id"],response="fixture",rating="demonstrated",assisted=False,reviewer="fixture",notes="fixture")
    def test_two_text_presentations_then_early_conversation(self):
        self.complete_text()
        self.complete_text()
        a=self.plan()
        self.assertEqual(a["text_presentations"],2)
        self.assertEqual(a["oral_presentations"],0)
        self.assertEqual(a["trajectory_phase"],"a0.phase.01")
        t=self.s.practice.course.targets[a["target"]]
        self.assertEqual(t["domain"],"speaking")
        self.assertEqual(a["action"],"teach")
    def test_text_cap_and_active_resume(self):
        a=self.plan(max_text_drills=0)
        self.assertIn(self.s.practice.course.targets[a["target"]]["tasks"][0]["modality"],("speech","say","hear","hear_say"))
        self.s.practice.mark_taught("p",a["target"])
        active=self.s.practice.present("p",a["target"])
        b=self.plan(max_text_drills=0)
        self.assertEqual(b["action"],"resume")
        self.assertEqual(b["attempt_id"],active["attempt_id"])
    def test_no_voice_keeps_text_cap_without_false_progress(self):
        with tempfile.TemporaryDirectory() as d:
            s=CourseSession(Path(d)/"p.sqlite",ROOT,allow_draft=True,clock=lambda:self.now)
            a=s.next_action("p","A0",started_at=self.now,max_diagnostics=0,conversation_first=True,max_text_drills=0)
            self.assertEqual(a["action"],"no_ready_task")
            self.assertEqual(a["reason"],"session_budget_exhausted")
            self.assertEqual(a["text_presentations"],0)
