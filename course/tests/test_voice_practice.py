import sys
import io
import json
import tempfile
import unittest
import wave
import struct
import math
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from course_session import CourseSession
from voice_practice import VoicePractice,VOICE_CAPABILITIES,combine_recordings,role_reply

def wav():
    b=io.BytesIO()
    with wave.open(b,"wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"".join(struct.pack("<h",int(2000*math.sin(2*math.pi*220*i/16000))) for i in range(16000)))
    return b.getvalue()

class IO:
    def __init__(self,capture=True):
        self.audio=wav()
        self.captured=capture
        self.spoken=[]
    def speak(self,text):
        self.spoken.append(text)
    def capture(self):
        return {"wav":self.audio,"text":"Hi, I'm Alex.","confirmed":True} if self.captured else None

class VoicePracticeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root=Path(temp.name)
        cls.s=CourseSession(cls.root/"voice.sqlite",ROOT,allow_draft=True,capabilities=VOICE_CAPABILITIES,
            clock=lambda:datetime(2026,1,1,tzinfo=timezone.utc))
    def setUp(self):
        self.s.delete_profile("p")
    def present(self,oid):
        self.s.practice.mark_taught("p",oid)
        return self.s.practice.present("p",oid)
    def role(self,system,user,schema):
        req=json.loads(user)
        self.assertNotIn("criterion",req)
        self.assertNotIn("ratings",req)
        self.assertNotIn("wav",req)
        return json.dumps({"reply":"Nice to meet you!" if req["turns"] else "Hello! What's your name?",
                           "status":"finish" if req["turns"] else "continue"})
    def review(self,req):
        self.assertIn("criterion",req)
        self.assertTrue(req["wav"].startswith(b"RIFF"))
        self.assertTrue(req["dimensions"])
        return {"ratings":{d:"demonstrated" for d in req["dimensions"]},"notes":"Synthetic protocol fixture, not real acoustic evidence."}
    def test_role_audio_and_actual_human_review_contract(self):
        a=self.present("en.a0.speaking.01.o01")
        v=VoicePractice(self.s.practice,self.role)
        local=IO()
        result=v.run("p",a["attempt_id"],local,reviewer="fixture",review=self.review)
        self.assertTrue(result["recorded"])
        self.assertEqual(len(local.spoken),2)
        self.assertEqual(result["rating"],"demonstrated")
        row=self.s.practice.evidence_history("p","en.a0.speaking.01.o01")[0]
        self.assertIn("speech_recording",row["artifact_hashes"])
        self.assertIn("turn_history",row["artifact_hashes"])
    def test_no_capture_and_deferred_review_do_not_grade(self):
        a=self.present("en.a0.phonology.03.o02")
        v=VoicePractice(self.s.practice,self.role)
        for capture,review in [(False,self.review),(True,lambda _:None)]:
            result=v.run("p",a["attempt_id"],IO(capture),reviewer="fixture",review=review)
            self.assertFalse(result["recorded"])
            self.assertEqual(self.s.practice.plan_target("p","en.a0.phonology.03.o02")["action"],"resume")
        result=v.run("p",a["attempt_id"],IO(),reviewer="fixture",review=self.review)
        self.assertTrue(result["recorded"])
    def test_role_cannot_finish_without_learner(self):
        with self.assertRaisesRegex(ValueError,"before learner"):
            role_reply(lambda *_:'{"reply":"Bye","status":"finish"}',{},{"content":"test"},[])
    def test_recordings_are_actual_wav_and_bounded(self):
        raw=combine_recordings([wav(),wav()])
        with wave.open(io.BytesIO(raw),"rb") as w:
            self.assertEqual(w.getnframes(),35200)
        with self.assertRaises(ValueError):
            combine_recordings([])
