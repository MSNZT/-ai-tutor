import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from remaining_diagnostics import RemainingDiagnostic
from audio_assets import recording_queue
from reader import CoursePackage

class RemainingDiagnosticsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d=RemainingDiagnostic(ROOT,allow_draft=True)
    def test_complete_second_context_coverage(self):
        self.assertEqual(len(self.d.tasks()),131)
        package=CoursePackage(ROOT,allow_draft=True)
        coverage=package.coverage()["levels"]
        for level in coverage.values():
            for domain in level["domains"].values():
                self.assertEqual(domain["outcomes_with_any_draft_delayed_item"],domain["outcomes"])
    def test_separate_context_and_rubric(self):
        for t in self.d.tasks():
            self.assertNotIn("criterion",t)
            self.assertNotIn("segments",t)
            self.assertNotIn("role",t)
            ctx=self.d.examiner_context(t["id"])
            self.assertEqual(bool(ctx["segments"]),bool(t["clip_id"]))
            self.assertEqual(bool(ctx["role"]),t["modality"] in ("dialogue","dialogue_write"))
            self.assertEqual(self.d.scorer_reference(t["id"])["outcome_id"],t["outcome_id"])
            if t["clip_id"]:
                self.assertEqual(t["availability"],"awaiting_reviewed_audio")
            elif t["modality"]!="text":
                self.assertEqual(t["availability"],"requires_speech_runtime")
    def test_audio_queue_includes_new_private_scripts(self):
        jobs=recording_queue(ROOT)["jobs"]
        new={j["clip_id"] for j in jobs if j["source_kind"]=="delayed"}
        self.assertEqual(new,{t["clip_id"] for t in self.d.tasks() if t["clip_id"]})
        self.assertEqual(len(new),49)

    def test_corrected_a0_delayed_recording_jobs_keep_fresh_content(self):
        jobs={j["clip_id"]:j for j in recording_queue(ROOT)["jobs"]}
        for task_id,expected in (
                ("delayed.en.a0.listening.02.o02.v1","Where are you now?"),
                ("delayed.en.a0.phonology.01.o02.v1","Home.")):
            with self.subTest(task_id=task_id):
                task=self.d.public_task(task_id)
                ctx=self.d.examiner_context(task_id)
                self.assertEqual([s["text"] for s in ctx["segments"]],[expected])
                self.assertEqual(jobs[task["clip_id"]]["segments"],ctx["segments"])

    def test_corrected_a0_reserve_recording_jobs_keep_fresh_content(self):
        jobs={j["task_id"]:j for j in recording_queue(ROOT)["jobs"]}
        for task_id,expected in (
                ("recovery.en.a0.listening.02.o02.initial.v1","Your name, please?"),
                ("recovery.en.a0.listening.02.o02.delayed.v1","What country are you from?"),
                ("recovery.en.a0.speaking.01.o02.delayed.v1","What's your age?")):
            with self.subTest(task_id=task_id):
                self.assertEqual(jobs[task_id]["source_kind"],"recovery")
                self.assertEqual([s["text"] for s in jobs[task_id]["segments"]],[expected])

    def test_all_text_pairs_routed_without_private_context(self):
        from grammar_diagnostics import TextDiagnostic
        text=TextDiagnostic(ROOT,allow_draft=True)
        self.assertEqual(text.coverage()["paired"],263)
        for t in self.d.tasks():
            oid=t["outcome_id"]
            if t["modality"]=="text":
                self.assertEqual(text.task_id(oid,"delayed"),t["id"])
                self.assertNotIn("segments",text.public_task(t["id"]))
                self.assertNotIn("role",text.scorer_reference(t["id"]))
            else:
                with self.assertRaisesRegex(ValueError,"text substitution not permitted"):
                    text.task_id(oid,"delayed")
