import sys
import io
import wave
import struct
import hashlib
import tempfile
import unittest
from pathlib import Path
from datetime import datetime,timezone,timedelta
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from unified_diagnostics import UnifiedDiagnostic,UnifiedExposureStore
from grammar_diagnostics import TextDiagnostic,ExposureStore
from a0_assessment import report as a0_report
from learning import PracticeCourse

def fixture_wav():
    # Synthetic signal tests the storage protocol, not actual speech.
    data=io.BytesIO()
    with wave.open(data,"wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(struct.pack("<h",400)*1600)
    return data.getvalue()

class UnifiedDiagnosticsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d=UnifiedDiagnostic(ROOT,allow_draft=True)
        cls.text=TextDiagnostic(ROOT,allow_draft=True)
        cls.ids={}
        for oid in cls.text.blocked_outcomes():
            task=cls.d.public_task(cls.d.task_id(oid,"initial"))
            cls.ids.setdefault(task["modality"],oid)
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path=Path(temp.name)/"exposure.sqlite"
        self.now=datetime(2026,1,1,tzinfo=timezone.utc)
        self.s=UnifiedExposureStore(self.path,self.d,clock=lambda:self.now,
            capabilities=("speech_recording","acoustic_or_human_review","turn_history","written_response"))
    def test_complete_pairs_and_private_boundary(self):
        self.assertEqual(self.d.coverage()["paired"],371)
        self.assertEqual(self.d.modality_coverage()["text"],263)
        for o in self.d.package.outcomes():
            oid=o["id"]
            a,b=(self.d.public_task(self.d.task_id(oid,s)) for s in ("initial","delayed"))
            self.assertNotEqual(a["id"],b["id"])
            self.assertEqual(a["modality"],b["modality"])
            self.assertEqual(a["requirements"],b["requirements"])
            self.assertNotIn("criterion",a)
            self.assertNotIn("role",b)
            self.assertNotIn("segments",b)
            if a["modality"]=="text":
                self.assertEqual(self.text.task_id(oid,"initial"),a["id"])
    def test_fail_closed_audio_and_no_capabilities(self):
        oid=self.ids["hear"]
        self.assertIn("reviewed_audio_adapter",self.s.readiness(oid,"initial")["missing"])
        with self.assertRaisesRegex(ValueError,"Reviewed audio adapter unavailable"):
            self.s.present("p",oid,"initial")
        self.assertEqual(self.s.evidence_history("p",oid),[])
        store=UnifiedExposureStore(self.path,self.d,clock=lambda:self.now)
        with self.assertRaisesRegex(ValueError,"capability"):
            store.present("p",self.ids["say"],"initial")
        with self.assertRaisesRegex(ValueError,"modality-aware"):
            ExposureStore(self.path,self.d).present("p",self.ids["say"],"initial")
    def test_shared_exposure_and_no_text_bypass(self):
        oid=self.ids["say"]
        a=self.s.present("p",oid,"initial")
        old=ExposureStore(self.path,self.text,clock=lambda:self.now)
        with self.assertRaisesRegex(ValueError,"active diagnostic"):
            old.present("p","en.a0.grammar.01.o01","initial")
        with self.assertRaises(ValueError):
            old.record("p",a["attempt_id"],response="transcript",rating="demonstrated",assisted=False,reviewer="fixture")
        with self.assertRaisesRegex(ValueError,"modality evidence"):
            self.s.record("p",a["attempt_id"],response="transcript",rating="demonstrated",assisted=False,reviewer="fixture")
        self.s.abandon("p",a["attempt_id"])
        self.assertEqual(self.s.evidence_history("p",oid)[0]["rating"],"ungraded")
        self.now+=timedelta(days=8)
        with self.assertRaisesRegex(ValueError,"initial response"):
            self.s.present("p",oid,"delayed")
        old.present("p","en.a0.grammar.01.o01","initial")
    def evidence(self,task):
        raw=fixture_wav()
        ratings={k:"demonstrated" for k in self.d.scorer_reference(task["id"])["dimensions"]}
        artifacts={"speech_recording":raw,"acoustic_or_human_review":{
            "recording_sha256":hashlib.sha256(raw).hexdigest(),"reviewer":"fixture",
            "notes":"Synthetic protocol fixture only","ratings":ratings}}
        if "turn_history" in task["requirements"]:
            artifacts["turn_history"]=[{"role":"interlocutor","text":"Hello"},{"role":"learner","text":"Hi"}]
        if "written_response" in task["requirements"]:
            artifacts["written_response"]="A test written response."
        return artifacts,ratings
    def test_speech_evidence_delay_and_privacy(self):
        oid=self.ids["say"]
        a=self.s.present("p",oid,"initial")
        artifacts,ratings=self.evidence(a["task"])
        with self.assertRaisesRegex(ValueError,"Complete modality"):
            self.s.record_evidence("p",a["attempt_id"],artifacts={},ratings=ratings,assisted=False,reviewer="fixture")
        bad=dict(artifacts)
        bad["speech_recording"]=b"transcript"
        with self.assertRaises(ValueError):
            self.s.record_evidence("p",a["attempt_id"],artifacts=bad,ratings=ratings,assisted=False,reviewer="fixture")
        r=self.s.record_evidence("p",a["attempt_id"],artifacts=artifacts,ratings=ratings,assisted=False,reviewer="fixture")
        self.assertEqual(r["mastery_status"],"not_validated")
        self.assertEqual(r["observation_status"],"provisional_observation")
        row=self.s.evidence_history("p",oid)[0]
        self.assertEqual(row["artifact_hashes"]["speech_recording"],hashlib.sha256(artifacts["speech_recording"]).hexdigest())
        self.assertNotIn("Synthetic protocol fixture",str(row))
        self.assertEqual(self.s.evidence_history("other",oid),[])
        with self.assertRaisesRegex(ValueError,"not due"):
            self.s.present("p",oid,"delayed")
        self.now+=timedelta(days=7)
        b=self.s.present("p",oid,"delayed")
        self.assertTrue(b["fresh_within_ledger"])
        self.s.delete_profile("p")
        self.assertEqual(self.s.evidence_history("p",oid),[])
    def test_a0_acoustic_technical_failure_is_not_a_language_gap(self):
        oid="en.a0.speaking.01.o01"
        a=self.s.present("p",oid,"initial")
        self.s.record_evidence("p",a["attempt_id"],artifacts={},ratings={},assisted=False,
                               reviewer="fixture",technical_failure=True)
        phases=PracticeCourse(self.d.package).trajectory["A0"]
        r=a0_report(self.s,"p",phases,{})
        item=next(i for i in r["outcomes"] if i["outcome_id"]==oid)
        self.assertEqual(item["initial"]["state"],"ungraded")
        self.assertTrue(item["initial"]["technical_failure"])
        self.assertFalse(item["language_gap"])
        self.assertTrue(item["fresh_check_required"])
        self.assertEqual(item["delayed"]["availability"],"needs_fresh_initial")
        self.assertEqual(r["totals"]["initial_candidates"],0)

    def test_dialogue_requires_turns_and_correct_review_binding(self):
        oid=self.ids["dialogue"]
        a=self.s.present("p",oid,"initial")
        self.assertTrue(self.d.examiner_role(a["task"]["id"]))
        artifacts,ratings=self.evidence(a["task"])
        bad=dict(artifacts)
        bad["turn_history"]=[{"role":"learner","text":"Only learner"}]
        with self.assertRaisesRegex(ValueError,"turn history"):
            self.s.record_evidence("p",a["attempt_id"],artifacts=bad,ratings=ratings,assisted=False,reviewer="fixture")
        bad=dict(artifacts)
        bad["acoustic_or_human_review"]=dict(artifacts["acoustic_or_human_review"],recording_sha256="0"*64)
        with self.assertRaisesRegex(ValueError,"Acoustic review"):
            self.s.record_evidence("p",a["attempt_id"],artifacts=bad,ratings=ratings,assisted=False,reviewer="fixture")
        self.s.record_evidence("p",a["attempt_id"],artifacts=artifacts,ratings=ratings,assisted=True,reviewer="fixture")
        self.assertEqual(self.s.evidence_history("p",oid)[0]["assisted"],1)
