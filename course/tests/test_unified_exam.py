import sys
import tempfile
import unittest
import wave
import struct
import math
from pathlib import Path
from datetime import datetime,timezone,timedelta
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from unified_diagnostics import UnifiedDiagnostic,UnifiedExposureStore
from unified_exam import UnifiedExamStore
from grammar_diagnostics import TextDiagnostic,ExposureStore
from reviewed_audio import ReviewedAudio
from audio_assets import recording_queue,REVIEW_CHECKS,digest
from learning import PracticeCourse,PracticeStore
from learner_model import LearnerModel
from a0_assessment import report as a0_report

class UnifiedExamTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d=UnifiedDiagnostic(ROOT,allow_draft=True)
        cls.form="assessment.en.a0.a"
        cls.queue=recording_queue(ROOT)
        cls.text=TextDiagnostic(ROOT,allow_draft=True)
        cls.course=PracticeCourse(cls.d.package)
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.now=datetime(2026,1,1,tzinfo=timezone.utc)
        path=self.root/"fixture.wav"
        with wave.open(str(path),"wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(b"".join(struct.pack("<h",int(2000*math.sin(2*math.pi*220*i/16000))) for i in range(16000)))
        self.raw=path.read_bytes()
        items=[]
        for j in self.queue["jobs"]:
            if not j["clip_id"].startswith("clip.exam.a0a."):
                continue
            items.append({"clip_id":j["clip_id"],"script_sha256":j["script_sha256"],"path":path.name,
                "sha256":digest(self.raw),"source_kind":"offline_tts","source":"synthetic fixture only",
                "license":"test only","settings":"fixture","voices":{s["speaker"]:s["speaker"] for s in j["segments"]},
                "review":{"status":"passed","reviewer":"fixture","review_date":"fixture","notes":"fixture",
                          "checks":{k:True for k in REVIEW_CHECKS}}})
        self.audio=ReviewedAudio(ROOT,self.root,{"schema_version":1,"course_version":self.queue["course_version"],"assets":items})
        self.s=UnifiedExposureStore(self.root/"db.sqlite",self.d,audio=self.audio,clock=lambda:self.now,
            capabilities=("written_response","playback_log","action_response","speech_recording","acoustic_or_human_review","turn_history"))
        self.e=UnifiedExamStore(self.s)
        self.first=self.e.package.public_form(self.form)["tasks"][0]["outcome_id"]
    def submit(self,f,a):
        t=a["task"]
        ratings={k:"demonstrated" for k in self.d.scorer_reference(t["id"])["dimensions"]}
        req=t["requirements"]
        if t["clip_id"]:
            p=self.s.begin_playback("p",a["attempt_id"])
            self.now+=timedelta(seconds=2)
            self.s.finish_playback("p",a["attempt_id"],p["playback_id"],completed=True)
        artifacts={}
        if "written_response" in req:
            artifacts["written_response"]="fixture"
        if "speech_recording" in req:
            artifacts["speech_recording"]=self.raw
            artifacts["acoustic_or_human_review"]={"recording_sha256":digest(self.raw),"reviewer":"fixture",
                "notes":"synthetic protocol fixture","ratings":ratings}
        if "turn_history" in req:
            artifacts["turn_history"]=[{"role":"interlocutor","text":"Hello"},{"role":"learner","text":"Hi"}]
        return self.e.submit("p",f,a["attempt_id"],artifacts=artifacts,ratings=ratings,assisted=False,reviewer="fixture")
    def test_form_reuses_evidence_and_withholds_until_complete(self):
        f=self.e.start("p",self.form)
        a=self.e.present("p",f)
        self.assertEqual(self.e.present("p",f)["attempt_id"],a["attempt_id"])
        self.assertFalse(self.e.present("p",f)["fresh_within_ledger"])
        with self.assertRaisesRegex(ValueError,"active exam"):
            self.s.present("p",self.first,"initial")
        with self.assertRaisesRegex(ValueError,"active exam"):
            self.s.record("p",a["attempt_id"],response="fixture",rating="demonstrated",assisted=False,reviewer="fixture")
        self.submit(f,a)
        self.assertFalse(self.s.observation_snapshot("p")[0]["response_present"])
        assessment=a0_report(self.s,"p",self.course.trajectory["A0"],{})
        item=next(r for r in assessment["outcomes"] if r["outcome_id"]==self.first)
        self.assertEqual(item["initial"]["state"],"withheld")
        self.assertIsNone(item["initial"]["dimensions"])
        self.assertFalse(item["initial"]["fresh_check_required"])
        self.assertTrue(assessment["blocked_by_active_attempt"])
        self.assertIsNone(assessment["next_check"])
        self.assertEqual(assessment["totals"]["initial_candidates"],0)
        self.assertIsNone(self.s.evidence_history("p",self.first)[0]["dimension_ratings"])
        self.assertIsNone(self.s.history("p",self.first)[0]["response_sha256"])
        with self.assertRaisesRegex(ValueError,"withheld"):
            self.e.report("p",f)
        for _ in range(8):
            self.submit(f,self.e.present("p",f))
        self.assertEqual(self.e.state("p",f)["completed_items"],9)
        report=self.e.complete("p",f)
        self.assertEqual(len(report["items"]),9)
        self.assertTrue(all(i["observation_status"]=="provisional_observation" for i in report["items"]))
        self.assertIsNone(report["level_awarded"])
        self.assertTrue(all(r["response_present"] for r in self.s.observation_snapshot("p")))
        assessment=a0_report(self.s,"p",self.course.trajectory["A0"],{})
        # The legacy nine-item form includes a production-phonology item.
        # It is kept in the ledger but never counts towards the mobile A0 exit.
        from a0_assessment import PRACTICE_ONLY
        practice_only=[r for r in report["items"] if r["outcome_id"] in PRACTICE_ONLY]
        self.assertEqual(len(practice_only),1)
        self.assertEqual(assessment["totals"]["initial_candidates"],8)
        row=next(r for r in assessment["outcomes"] if r["outcome_id"]==practice_only[0]["outcome_id"])
        self.assertEqual(row["initial"]["state"],"not_assessed")
        self.assertFalse(row["initial"]["independent_candidate"])
        self.assertEqual(assessment["totals"]["paired_candidates"],0)
        self.assertFalse(assessment["blocked_by_active_attempt"])
        self.assertIsNone(assessment["level_awarded"])
        with self.assertRaisesRegex(ValueError,"already exposed"):
            self.s.present("p",self.first,"initial")
        self.now+=timedelta(days=7)
        self.s.present("p",self.first,"delayed")
    def test_previous_single_item_blocks_form(self):
        a=self.s.present("p",self.first,"initial")
        self.s.abandon("p",a["attempt_id"])
        with self.assertRaisesRegex(ValueError,"previously exposed"):
            self.e.start("p",self.form)
        self.assertTrue(self.e.start("other",self.form))
    def test_abandon_and_resume_policy(self):
        f=self.e.start("p",self.form)
        a=self.e.present("p",f)
        self.submit(f,a)
        b=self.e.present("p",f)
        self.e.abandon("p",f)
        self.assertEqual(self.e.state("p",f)["status"],"abandoned")
        self.assertFalse(self.s.observation_snapshot("p")[0]["response_present"])
        self.assertFalse(self.s.active_form("p"))
        assessment=a0_report(self.s,"p",self.course.trajectory["A0"],{})
        self.assertEqual(assessment["totals"]["initial_candidates"],0)
        self.assertEqual(assessment["totals"]["fresh_checks_required"],2)
        self.assertFalse(assessment["blocked_by_active_attempt"])
        with self.assertRaisesRegex(ValueError,"already started"):
            self.e.start("p",self.form)
        self.now+=timedelta(days=8)
        with self.assertRaisesRegex(ValueError,"initial response"):
            self.s.present("p",self.first,"delayed")
        with self.assertRaisesRegex(ValueError,"already exposed"):
            self.s.present("p",b["task"]["outcome_id"],"initial")
        self.s.delete_profile("p")
        self.assertTrue(self.e.start("p",self.form))
    def test_legacy_text_api_and_planner_share_lock(self):
        f=self.e.start("p",self.form)
        old=ExposureStore(self.s.path,self.text,clock=lambda:self.now)
        with self.assertRaisesRegex(ValueError,"active exam"):
            old.present("p",self.first,"initial")
        practice=PracticeStore(self.root/"practice.sqlite",self.course,clock=lambda:self.now)
        model=LearnerModel(practice,self.s)
        self.assertEqual(model.next_action("p","A0",started_at=self.now)["action"],"resume_exam")
        with self.assertRaisesRegex(ValueError,"Unknown exam"):
            self.e.state("other",f)
    def test_missing_assets_blocks_start(self):
        store=UnifiedExposureStore(self.root/"other.sqlite",self.d,clock=lambda:self.now)
        e=UnifiedExamStore(store)
        self.assertFalse(next(x for x in e.catalog("p","A0") if x["id"]==self.form)["ready"])
        with self.assertRaises(ValueError):
            e.start("p",self.form)
        self.assertIsNone(store.active_form("p"))
