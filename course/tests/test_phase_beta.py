import sys
import tempfile
import unittest
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from course_session import CourseSession
from pilot import PilotPractice,readiness
from audio_assets import recording_queue,practice_phase_jobs
from voice_practice import FORMATIVE_CAPABILITIES

class PhaseBetaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.now=datetime(2026,1,1,tzinfo=timezone.utc)
        cls.s=CourseSession(Path(tmp.name)/"p.sqlite",ROOT,allow_draft=True,
            capabilities=("written_response",*FORMATIVE_CAPABILITIES),formative_voice=True,
            capture_limit_seconds=20,clock=lambda:cls.now)
        cls.p=PilotPractice(cls.s,allow_supervised_voice=True)
        cls.phase="a0.phase.01"
    def setUp(self):
        self.s.delete_profile("p")
    def test_scoped_readiness_and_private_audio_selection(self):
        report=readiness(self.s,"A0",self.phase)
        self.assertEqual(len(report["phases"]),1)
        self.assertEqual(report["phases"][0]["outcomes"],10)
        self.assertFalse(report["all_practice_targets_routable"])
        self.assertFalse(report["live_devices_tested"])
        self.assertFalse(report["provider_tested"])
        self.assertTrue(report["practice_audio"])
        self.assertTrue(all(set(c)=={"clip_id","reviewed_available","synthesis_recipe_available"}
                            and not c["reviewed_available"] and not c["synthesis_recipe_available"]
                            for c in report["practice_audio"]))
        queue=recording_queue(ROOT)
        jobs=practice_phase_jobs(ROOT,queue,self.phase)
        self.assertEqual({j["clip_id"] for j in jobs},{c["clip_id"] for c in report["practice_audio"]})
        self.assertTrue(all(j["source_kind"] in ("audio_unit","integrated") for j in jobs))
        self.assertTrue(all(j["task_id"].startswith(("task.en.a0.listening.02.o01.","task.en.a0.phonology.03.o02.")) for j in jobs))
        with self.assertRaises(ValueError):
            readiness(self.s,"A1",self.phase)
    def test_scope_and_budget_do_not_move_to_next_phase(self):
        scope=self.s.practice.course.phase_outcomes("A0",self.phase)
        result=self.p.plan("p","A0",started_at=self.now,phase=self.phase)
        self.assertIn(result["outcome_id"],scope)
        # With no new target budget, never reach out of scope.
        a=self.p.plan("p","A0",started_at=self.now,phase=self.phase,max_new_targets=0)
        self.assertEqual(a["action"],"no_ready_task")
        self.assertEqual(a["phase_scope"],self.phase)
    def test_existing_out_of_scope_attempt_preserved(self):
        target="en.a0.grammar.03.o01"
        self.s.practice.mark_taught("p",target)
        attempt=self.s.practice.present("p",target)
        a=self.p.plan("p","A0",started_at=self.now,phase=self.phase)
        self.assertEqual(a["action"],"resolve_phase_attempt")
        self.assertEqual(a["attempt_id"],attempt["attempt_id"])
        self.assertEqual(self.p.plan("p","A0",started_at=self.now)["action"],"resume")
    def test_scope_applies_to_diagnostic_placement(self):
        scope=self.s.practice.course.phase_outcomes("A0",self.phase)
        a=self.s.next_action("p","A0",started_at=self.now,phase=self.phase,placement=True,max_diagnostics=1)
        self.assertEqual(a["action"],"present_diagnostic")
        self.assertIn(a["outcome"],scope)
