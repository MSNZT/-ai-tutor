import sys
import json
import tempfile
import unittest
import wave
import struct
import math
from pathlib import Path
from datetime import datetime,timezone,timedelta
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from course_session import CourseSession
from pilot import PilotPractice,readiness,PILOT_CAPABILITIES
from audio_assets import recording_queue,REVIEW_CHECKS,digest
from reviewed_audio import ReviewedAudio

class PilotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root=Path(tmp.name)
        cls.now=datetime(2026,1,1,tzinfo=timezone.utc)
        path=cls.root/"fixture.wav"
        with wave.open(str(path),"wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(b"".join(struct.pack("<h",int(2000*math.sin(2*math.pi*220*i/16000))) for i in range(16000)))
        items=[]
        queue=recording_queue(ROOT)
        for j in queue["jobs"]:
            if not (j["clip_id"].startswith("clip.en.a0.listening.02.o03.") or j["clip_id"].startswith("clip.en.a0.listening.02.o01.")):
                continue
            items.append({"clip_id":j["clip_id"],"script_sha256":j["script_sha256"],"path":path.name,"sha256":digest(path.read_bytes()),
                "source_kind":"offline_tts","source":"synthetic fixture only","license":"test only","settings":"fixture",
                "voices":{s["speaker"]:s["speaker"] for s in j["segments"]},
                "review":{"status":"passed","reviewer":"fixture","review_date":"fixture","notes":"fixture","checks":{k:True for k in REVIEW_CHECKS}}})
        cls.audio=ReviewedAudio(ROOT,cls.root,{"schema_version":1,"course_version":queue["course_version"],"assets":items})
        cls.s=CourseSession(cls.root/"pilot.sqlite",ROOT,allow_draft=True,capabilities=PILOT_CAPABILITIES,audio=cls.audio,clock=lambda:cls.now)
    def setUp(self):
        self.s.delete_profile("p")
    def start(self,target):
        self.s.practice.mark_taught("p",target)
        return self.s.practice.present("p",target)
    def play(self,raw):
        self.assertTrue(raw.startswith(b"RIFF"))
        type(self).now+=timedelta(seconds=2)
    def test_preflight_honest_scope(self):
        report=readiness(self.s)
        self.assertEqual(len(report["phases"]),4)
        self.assertFalse(report["production_ready"])
        self.assertTrue(any("speech_recording" in p["blocked_requirements"] for p in report["phases"]))
        self.assertEqual(sum(p["outcomes"] for p in report["phases"]),57)
    def test_action_and_playback_failure(self):
        pilot=PilotPractice(self.s)
        a=self.start("en.a0.listening.02.o03")
        aid=a["attempt_id"]
        with self.assertRaisesRegex(ValueError,"Completed playback"):
            pilot.answer("p",aid,0)
        def fail(raw):
            raise RuntimeError("no device")
        with self.assertRaisesRegex(RuntimeError,"no device"):
            pilot.playback("p",aid,fail)
        pilot.playback("p",aid,self.play)
        result=pilot.answer("p",aid,0)
        self.assertTrue(result["assisted"])
        self.assertEqual(result["rating"],"demonstrated")
    def test_listening_model_abstention_and_retry(self):
        a=self.start("en.a0.listening.02.o01")
        aid=a["attempt_id"]
        p=PilotPractice(self.s,lambda *_:"not json")
        p.playback("p",aid,self.play)
        self.assertFalse(p.answer("p",aid,"приветствие")["recorded"])
        def provider(system,user,schema):
            request=json.loads(user)
            self.assertIn("dimension",request)
            self.assertNotIn("segments",request)
            return json.dumps({"verdict":"correct","target":"demonstrated","evidence":"приветствие","feedback_ru":"Верно.","correction":""})
        result=PilotPractice(self.s,provider).answer("p",aid,"приветствие")
        self.assertTrue(result["recorded"])
        self.assertEqual(result["rating"],"demonstrated")
    def test_text_route_is_existing_grader(self):
        a=self.start("en.a0.grammar.01.o01")
        self.assertIn("options",a["task"])
        pilot=PilotPractice(self.s)
        correct=a["task"]["options"][pilot.text.keys[a["task"]["id"]]["correct_index"]]
        self.assertTrue(pilot.answer("p",a["attempt_id"],correct)["recorded"])
