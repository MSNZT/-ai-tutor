"""All 57 A0 diagnostic pairs through actual exposure and evidence storage.

Synthetic PCM and explicit fixture-only reviewer decisions exercise protocol
contracts; no assets, grades or release evidence are distributed or retained.
"""
import json
import os
import sys
import tempfile
import unittest
import wave
import struct
import math
from collections import Counter
from datetime import datetime,timezone,timedelta
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

from audio_assets import recording_queue,REVIEW_CHECKS,digest
from reviewed_audio import ReviewedAudio
from unified_diagnostics import UnifiedDiagnostic,UnifiedExposureStore,CAPABILITIES
from voice_practice import FORMATIVE_CAPABILITIES
from a0_spoken import CAPABILITY as SPOKEN_CONTENT
from a0_assessment import report as a0_report
from learning import PracticeCourse

REVIEWER="synthetic_protocol_fixture_not_human_review"

def write_signal(path,frequency):
    with wave.open(str(path),"wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"".join(struct.pack("<h",int(2000*math.sin(2*math.pi*frequency*i/16000))) for i in range(16000)))
    return path.read_bytes()

class A0DiagnosticE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.folder=Path(temp.name)
        cls.now=datetime(2026,1,1,tzinfo=timezone.utc)
        cls.catalog=UnifiedDiagnostic(ROOT,allow_draft=True)
        cls.outcomes=[o["id"] for o in cls.catalog.package.outcomes() if o["id"].startswith("en.a0.")]
        cls.tasks={(oid,stage):cls.catalog.public_task(cls.catalog.task_id(oid,stage))
                   for oid in cls.outcomes for stage in ("initial","delayed")}
        queue=recording_queue(ROOT)
        jobs={j["clip_id"]:j for j in queue["jobs"]}
        clips=sorted({t["clip_id"] for t in cls.tasks.values() if t["clip_id"]})
        items=[]
        for i,cid in enumerate(clips):
            job=jobs[cid]
            path=cls.folder/(cid+".wav")
            raw=write_signal(path,220+i)
            items.append({"clip_id":cid,"script_sha256":job["script_sha256"],
                          "path":path.name,"sha256":digest(raw),
                          "source_kind":"offline_tts","source":REVIEWER,
                          "license":"Synthetic test signal only",
                          "settings":"fixture sine, not speech",
                          "voices":{s["speaker"]:s["speaker"] for s in job["segments"]},
                          "review":{"status":"passed","reviewer":REVIEWER,
                                    "review_date":"2026-01-01","notes":"Fixture structural admission only",
                                    "checks":{k:True for k in REVIEW_CHECKS}}})
        cls.audio=ReviewedAudio(ROOT,cls.folder,{"schema_version":1,
                                 "course_version":queue["course_version"],"assets":items})
        cls.clips=len(clips)
        cls.speech=write_signal(cls.folder/"synthetic-learner.wav",317)

    def store(self,name,*,audio=None,capabilities=()):
        return UnifiedExposureStore(self.folder/(name+".sqlite"),self.catalog,
                                    clock=lambda:self.now,audio=audio,capabilities=capabilities)

    def test_all_pairs_with_and_without_required_capabilities(self):
        default=self.store("no-assets",capabilities=("written_response",*FORMATIVE_CAPABILITIES))
        full=self.store("fixture-only",audio=self.audio,capabilities=CAPABILITIES-{SPOKEN_CONTENT})
        self.assertEqual(len(self.outcomes),57)
        blocked=[]
        reasons=Counter()
        for oid in self.outcomes:
            missing=set()
            for stage in ("initial","delayed"):
                missing.update(default.readiness(oid,stage)["missing"])
                self.assertTrue(full.readiness(oid,stage)["ready"])
            if missing:
                reasons.update(missing)
                blocked.append({"outcome_id":oid,"missing":sorted(missing),
                                "modalities":[self.tasks[(oid,s)]["modality"] for s in ("initial","delayed")],
                                "required_clips":[self.tasks[(oid,s)]["clip_id"] for s in ("initial","delayed")
                                                  if self.tasks[(oid,s)]["clip_id"]]})
                with self.assertRaises(ValueError):
                    default.present("blocked",oid,"initial")
                self.assertEqual(default.evidence_history("blocked",oid),[])
        self.assertEqual(len(blocked),20)
        counts=Counter()
        for stage in ("initial","delayed"):
            if stage=="delayed":
                self.now+=timedelta(days=7)
            for oid in self.outcomes:
                task=self.tasks[(oid,stage)]
                a=full.present("fixture",oid,stage)
                aid=a["attempt_id"]
                self.assertEqual(a["task"],task)
                self.assertTrue(a["fresh_within_ledger"])
                self.assertEqual(a["mastery_status"],"not_validated")
                self.assertFalse(any(k in task for k in ("segments","criterion","role")))
                # An active task is resumable but cannot be re-exposed as fresh.
                self.assertTrue(full.present("fixture",oid,stage)["resumed"])
                if task["modality"]=="text":
                    result=full.record("fixture",aid,response="Synthetic written response "+stage,
                                       rating="demonstrated",assisted=False,reviewer=REVIEWER)
                else:
                    if task["clip_id"]:
                        playback=full.begin_playback("fixture",aid)
                        self.assertTrue(playback["wav"].startswith(b"RIFF"))
                        self.now+=timedelta(seconds=2)
                        full.finish_playback("fixture",aid,playback["playback_id"],completed=True)
                    ratings={k:"demonstrated" for k in self.catalog.scorer_reference(task["id"])["dimensions"]}
                    requirements=set(task["requirements"])
                    artifacts={}
                    if "speech_recording" in requirements:
                        artifacts.update(speech_recording=self.speech,acoustic_or_human_review={
                            "recording_sha256":digest(self.speech),"reviewer":REVIEWER,
                            "notes":"Synthetic protocol fixture; no actual learner or reviewer","ratings":ratings})
                    if "turn_history" in requirements:
                        artifacts["turn_history"]=[{"role":"interlocutor","text":"Hello"},{"role":"learner","text":"Hi"}]
                    if "written_response" in requirements:
                        artifacts["written_response"]="Synthetic response "+stage
                    if "action_response" in requirements:
                        artifacts["action_response"]=0
                    result=full.record_evidence("fixture",aid,artifacts=artifacts,ratings=ratings,
                                                assisted=False,reviewer=REVIEWER)
                    self.assertEqual(result["observation_status"],"provisional_observation")
                    self.assertFalse(result["technical_failure"])
                self.assertEqual(result["mastery_status"],"not_validated")
                self.assertEqual(result["rating"],"demonstrated")
                counts[task["modality"]]+=1
                with self.assertRaisesRegex(ValueError,"already exposed"):
                    full.present("fixture",oid,stage)
                if stage=="initial":
                    with self.assertRaisesRegex(ValueError,"not due"):
                        full.present("fixture",oid,"delayed")
                else:
                    history=full.evidence_history("fixture",oid)
                    self.assertEqual([r["stage"] for r in history],["initial","delayed"])
                    self.assertEqual(len({r["task"] for r in history}),2)
                    self.assertEqual(full.evidence_history("other",oid),[])
        self.assertEqual(sum(counts.values()),114)
        self.assertEqual(len(full.observation_snapshot("fixture")),114)
        phases=PracticeCourse(self.catalog.package).trajectory["A0"]
        progress={p["id"]:{"total_steps":1,"completed_steps":1,"deferred_steps":0,
                            "pending_tutor_reply":False} for p in phases}
        assessment=a0_report(full,"fixture",phases,progress)
        self.assertEqual(assessment["totals"]["paired_candidates"],53)
        self.assertEqual(assessment["status"],"paired_candidates_for_review")
        self.assertEqual(assessment["totals"]["runtime_blocked"],0)
        self.assertEqual(assessment["fresh_checks_required"],[])
        self.assertIsNone(assessment["level_awarded"])
        self.assertFalse(assessment["promotion_automatic"])
        result={"scope":"synthetic_protocol_only_no_human_or_acoustic_validation",
                "diagnostic_pairs":57,"presentations":114,"modalities":dict(counts),
                "default_formative_routable_pairs":57-len(blocked),"default_blocked_pairs":len(blocked),
                "blocked_reasons_nonexclusive":dict(reasons),"blocked":blocked,
                "fixture_clip_count":self.clips,"all_pairs_routable_with_fixture_capabilities":True}
        full.delete_profile("fixture")
        self.assertEqual(full.observation_snapshot("fixture"),[])
        print("A0_DIAGNOSTIC_E2E_SUMMARY="+json.dumps({k:v for k,v in result.items() if k!="blocked"},sort_keys=True),flush=True)
        output=os.environ.get("A0_DIAGNOSTIC_E2E_REPORT")
        if output:
            Path(output).write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")

if __name__=="__main__":
    unittest.main(verbosity=2)
