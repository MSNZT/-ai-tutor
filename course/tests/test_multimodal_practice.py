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
from reader import CoursePackage
from learning import PracticeCourse,PracticeStore
from multimodal_practice import MultimodalPracticeStore
from reviewed_audio import ReviewedAudio
from audio_assets import recording_queue,REVIEW_CHECKS,digest

class MultimodalPracticeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        cls.queue=recording_queue(ROOT)
        cls.caps=("written_response","playback_log","action_response","speech_recording","acoustic_or_human_review","turn_history")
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
            if j["source_kind"] not in ("audio_unit","integrated"):
                continue
            items.append({"clip_id":j["clip_id"],"script_sha256":j["script_sha256"],"path":path.name,
                "sha256":digest(self.raw),"source_kind":"offline_tts","source":"synthetic fixture only",
                "license":"test only","settings":"fixture","voices":{s["speaker"]:s["speaker"] for s in j["segments"]},
                "review":{"status":"passed","reviewer":"fixture","review_date":"fixture","notes":"fixture",
                          "checks":{k:True for k in REVIEW_CHECKS}}})
        self.audio=ReviewedAudio(ROOT,self.root,{"schema_version":1,"course_version":self.queue["course_version"],"assets":items})
        self.s=MultimodalPracticeStore(self.root/"practice.sqlite",self.course,capabilities=self.caps,audio=self.audio,clock=lambda:self.now)
        self.turns=[{"role":"interlocutor","text":"Hello"},{"role":"learner","text":"Hi"}]
    def start(self,target):
        self.s.mark_taught("p",target)
        return self.s.present("p",target)
    def evidence(self,a):
        c=self.s.task_contract(a["task"]["id"])
        ratings={k:"demonstrated" for k in c["dimensions"]}
        req=c["requirements"]
        artifacts={}
        if "speech_recording" in req:
            artifacts["speech_recording"]=self.raw
            artifacts["acoustic_or_human_review"]={"recording_sha256":digest(self.raw),"reviewer":"fixture","notes":"fixture only","ratings":ratings}
        if "written_response" in req:
            artifacts["written_response"]="fixture"
        if "turn_history" in req:
            artifacts["turn_history"]=self.turns
        if "action_response" in req:
            artifacts["action_response"]=0
        return artifacts,ratings
    def play(self,a,speed=1.0):
        p=self.s.begin_playback("p",a["attempt_id"],speed=speed)
        self.now+=timedelta(seconds=3)
        self.s.finish_playback("p",a["attempt_id"],p["playback_id"],completed=True)
    def submit(self,a,artifacts=None):
        data,ratings=self.evidence(a)
        return self.s.record_evidence("p",a["attempt_id"],artifacts=data if artifacts is None else artifacts,ratings=ratings,
            assisted=False,reviewer="fixture",notes="fixture")
    def test_all_targets_have_runtime_contract(self):
        self.assertTrue(all(self.s.target_ready(t) for t in self.course.targets))
        self.assertEqual(len([t for t in self.course.targets.values() if t["kind"]=="audio_unit"]),57)
        for t in self.course.targets.values():
            if not t["text_ready"]:
                for k in t["tasks"]:
                    self.assertTrue(self.s.task_contract(k["id"])["dimensions"])
                    self.assertTrue(self.s.scorer_reference(k["id"])["criterion"])
    def test_no_capability_no_credit_and_legacy_guard(self):
        oid="en.a0.phonology.01.o01"
        blocked=MultimodalPracticeStore(self.root/"blocked.sqlite",self.course)
        self.assertFalse(blocked.readiness(oid)["ready"])
        self.assertEqual(blocked.plan_target("p",oid)["action"],"blocked")
        a=self.start(oid)
        old=PracticeStore(self.s.path,self.course)
        with self.assertRaisesRegex(ValueError,"modality evidence"):
            old.record("p",a["attempt_id"],response="transcript",rating="demonstrated",assisted=False,reviewer="fixture",notes="fixture")
        with self.assertRaisesRegex(ValueError,"Complete modality"):
            self.submit(a,{})
        self.assertEqual(self.submit(a)["rating"],"demonstrated")
        self.assertNotEqual(self.s.present("p",oid)["task"]["id"],a["task"]["id"])
    def test_listening_and_action_no_transcript_substitution(self):
        oid="en.a0.listening.02.o03"
        a=self.start(oid)
        with self.assertRaisesRegex(ValueError,"Completed playback"):
            self.submit(a)
        self.play(a,0.8)
        with self.assertRaisesRegex(ValueError,"action selection"):
            self.submit(a,{"action_response":"open"})
        r=self.submit(a)
        self.assertTrue(r["assisted"])
        self.assertEqual(self.s.plan_target("p",oid)["action"],"review_wait")
    def test_integrated_audio_is_same_bound_source(self):
        oid="en.a0.integration.01.o02"
        a=self.start(oid)
        self.play(a)
        self.submit(a)
        b=self.s.present("p",oid)
        ca,cb=(self.s.task_contract(x["task"]["id"]) for x in (a,b))
        self.assertEqual(ca["clip_id"],cb["clip_id"])
        self.assertEqual(cb["source_task_id"],a["task"]["id"])
        with self.assertRaisesRegex(ValueError,"Completed playback"):
            self.submit(b)
        self.play(b)
        self.submit(b)
        self.assertTrue(self.s.plan_target("p",oid)["initial_practice_complete"])
    def test_dialogue_write_must_match_prior_turns(self):
        oid="en.b1.integration.01.o02"
        a=self.start(oid)
        self.assertTrue(self.s.role_for_task(a["task"]["id"])["content"])
        self.submit(a)
        b=self.s.present("p",oid)
        data,_=self.evidence(b)
        data["turn_history"]=[{"role":"interlocutor","text":"Different"},{"role":"learner","text":"OK"}]
        with self.assertRaisesRegex(ValueError,"previous dialogue"):
            self.submit(b,data)
        self.submit(b)
        self.assertTrue(self.s.plan_target("p",oid)["initial_practice_complete"])
    def test_failure_privacy_and_resume(self):
        oid="en.a0.listening.01.o01"
        a=self.start(oid)
        self.s.begin_playback("p",a["attempt_id"])
        self.s.abandon("p",a["attempt_id"])
        self.assertTrue(self.s.evidence_history("p",oid)[0]["technical_failure"])
        self.assertFalse(self.s.evidence_history("other",oid))
        self.assertEqual(self.s.plan_target("p",oid)["action"],"review_wait")
        self.now+=timedelta(days=1)
        b=self.s.present("p",oid)
        self.assertNotEqual(a["attempt_id"],b["attempt_id"])
        self.play(b)
        self.submit(b)
        self.assertNotIn("fixture",str(self.s.evidence_history("p",oid)))
        self.s.delete_profile("p")
        self.assertEqual(self.s.evidence_history("p",oid),[])
