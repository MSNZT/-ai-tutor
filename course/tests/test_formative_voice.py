import sys
import io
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
from voice_practice import VoicePractice,FORMATIVE_CAPABILITIES,formative_feedback

def wav():
    b=io.BytesIO()
    with wave.open(b,"wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"".join(struct.pack("<h",int(2000*math.sin(2*math.pi*220*i/16000))) for i in range(16000)))
    return b.getvalue()

class IO:
    def speak(self,text):
        pass
    def capture(self):
        return {"wav":wav(),"text":"Hi, I'm Alex.","confirmed":True}

class FormativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root=Path(temp.name)
        cls.now=datetime(2026,1,1,tzinfo=timezone.utc)
        cls.s=CourseSession(cls.root/"voice.sqlite",ROOT,allow_draft=True,capabilities=FORMATIVE_CAPABILITIES,
            clock=lambda:cls.now,formative_voice=True)
    def setUp(self):
        type(self).now=datetime(2026,1,1,tzinfo=timezone.utc)
        self.s.delete_profile("p")
    def present(self,oid):
        self.s.practice.mark_taught("p",oid)
        return self.s.practice.present("p",oid)
    def provider(self,system,user,schema):
        req=json.loads(user)
        self.assertNotIn("wav",req)
        if "role" in req:
            return json.dumps({"reply":"Nice to meet you!" if req["turns"] else "Hello! What's your name?",
                               "status":"finish" if req["turns"] else "continue"})
        self.assertFalse(set(req["dimensions"])&{"intelligibility","target_acoustic_feature","modality_evidence"})
        return json.dumps({d:{"verdict":"correct","target":"demonstrated","evidence":"Hi, I'm Alex.","feedback_ru":"Верно.","correction":""} for d in req["dimensions"]})
    def test_formative_conversation_records_no_acoustic_credit(self):
        oid="en.a0.speaking.01.o01"
        a=self.present(oid)
        result=VoicePractice(self.s.practice,self.provider).run("p",a["attempt_id"],IO(),reviewer="deepseek:deepseek-flash",formative=True)
        self.assertEqual(result["status"],"formative_voice_observation")
        self.assertEqual(result["rating"],"ungraded")
        self.assertEqual(result["ratings"]["intelligibility"],"ungraded")
        self.assertEqual(result["ratings"]["task_fulfilment"],"demonstrated")
        h=self.s.practice.evidence_history("p",oid)[0]
        self.assertNotIn("acoustic_or_human_review",h["artifact_hashes"])
        self.assertIn("formative_transcript",h["artifact_hashes"])
        self.assertEqual(self.s.practice.plan_target("p",oid)["action"],"review_wait")
        self.assertFalse(self.s.snapshot("p")["outcomes"][oid]["practice"]["all_initial_complete"])
        self.assertFalse(self.s.diagnostics.readiness(oid,"initial")["ready"])
    def test_phonology_no_transcript_model_grade(self):
        oid="en.a0.phonology.03.o02"
        a=self.present(oid)
        def fail(*args):
            self.fail("phonology must not call text grader")
        result=VoicePractice(self.s.practice,fail).run("p",a["attempt_id"],IO(),reviewer="local:gemma-12b-q4",formative=True)
        self.assertTrue(result["recorded"])
        self.assertEqual(set(result["ratings"].values()),{"ungraded"})
    def test_forged_acoustic_grade_rejected(self):
        a=self.present("en.a0.phonology.03.o02")
        c=self.s.practice.task_contract(a["task"]["id"])
        with self.assertRaisesRegex(ValueError,"Transcript cannot grade"):
            self.s.practice.record_evidence("p",a["attempt_id"],artifacts={"speech_recording":wav()},
                ratings={d:"demonstrated" for d in c["dimensions"]},assisted=False,reviewer="model",notes="fixture",formative_transcript="hello")
    def test_no_same_day_repeat_and_next_day_rotates_context(self):
        oid="en.a0.speaking.01.o01"
        a=self.present(oid)
        v=VoicePractice(self.s.practice,self.provider)
        v.run("p",a["attempt_id"],IO(),reviewer="model",formative=True)
        self.assertEqual(self.s.practice.plan_target("p",oid)["action"],"review_wait")
        type(self).now+=timedelta(days=1)
        b=self.s.practice.present("p",oid)
        self.assertNotEqual(a["task"]["id"],b["task"]["id"])
        self.assertEqual(b["task"]["sequence"],3)
        v.run("p",b["attempt_id"],IO(),reviewer="model",formative=True)
        self.assertEqual(self.s.practice.plan_target("p",oid)["action"],"review_wait")
        self.assertFalse(self.s.snapshot("p")["outcomes"][oid]["practice"]["all_initial_complete"])
    def test_single_model_call_and_evidence_guard(self):
        calls=[]
        def provider(system,user,schema):
            calls.append(json.loads(user))
            return json.dumps({"language_control":{"verdict":"correct","target":"demonstrated","evidence":"Hi","feedback_ru":"Верно.","correction":""},
                  "task_fulfilment":{"verdict":"correct","target":"demonstrated","evidence":"not said","feedback_ru":"Верно.","correction":""}})
        r=formative_feedback(provider,{},"criterion",["language_control","task_fulfilment","intelligibility"],"Hi",[])
        self.assertEqual(len(calls),1)
        self.assertEqual(r["ratings"],{"language_control":"demonstrated","task_fulfilment":"ungraded","intelligibility":"ungraded"})
    def test_invalid_provider_abstains(self):
        r=formative_feedback(lambda *_:"invalid",{},"criterion",["language_control","intelligibility"],"Hi",[])
        self.assertEqual(set(r["ratings"].values()),{"ungraded"})
