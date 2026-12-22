"""Model-free coverage and adversarial recovery fixtures. No real student evidence."""
import io
import json
import struct
import sys
import tempfile
import unittest
import wave
from datetime import datetime,timedelta,timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

from a0_assessment import report
from a0_diagnostic_runner import grade,ACTION_OPTIONS
from a0_recovery import plan,RETRY_DELAY,valid_pair
from a0_reserve_recipes import BY_TASK
from a0_spoken import OUTCOMES,CAPABILITY,POLICY,dimensions,resolve_cue,closing_cue,validate_turns
from audio_assets import recording_queue,digest,REVIEW_CHECKS
from grammar_diagnostics import MIN_DELAY
from learning import PracticeCourse
from reviewed_audio import ReviewedAudio
from unified_diagnostics import UnifiedDiagnostic,UnifiedExposureStore


def pcm(seed):
    file=io.BytesIO()
    with wave.open(file,"wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"".join(struct.pack("<h",(i*39+seed)%1000-500) for i in range(3200)))
    return file.getvalue()


class NontextRecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog=UnifiedDiagnostic(ROOT,allow_draft=True)
        cls.phases=PracticeCourse(cls.catalog.package).trajectory["A0"]
        cls.queue=recording_queue(ROOT)
        cls.jobs={x["clip_id"]:x for x in cls.queue["jobs"]}

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.now=datetime(2026,1,1,tzinfo=timezone.utc)
        self.oid="en.a0.listening.01.o01"
        self.path=self.root/"learner.sqlite"

    def audio(self,tasks,*,identical=False):
        items=[]
        for i,tid in enumerate(tasks):
            task=self.catalog.public_task(tid)
            clip=task["clip_id"]
            job=self.jobs[clip]
            wav=self.root/(clip+".wav")
            raw=pcm(0 if identical else i+1)
            wav.write_bytes(raw)
            items.append({"clip_id":clip,"path":wav.name,"sha256":digest(raw),
                          "script_sha256":job["script_sha256"],
                          "source_kind":"offline_tts","source":"synthetic fixture only",
                          "license":"test fixture","settings":"not speech",
                          "voices":{s["speaker"]:s["speaker"] for s in job["segments"]},
                          "review":{"status":"passed","reviewer":"protocol fixture",
                                    "review_date":"2026-01-01","notes":"not actual reviewed speech",
                                    "checks":dict.fromkeys(REVIEW_CHECKS,True)}})
        return ReviewedAudio(ROOT,self.root,{"schema_version":1,
            "course_version":self.catalog.version,"assets":items})

    def store(self,*,audio=None):
        return UnifiedExposureStore(self.path,self.catalog,clock=lambda:self.now,audio=audio,
            capabilities=("written_response","playback_log","action_response",CAPABILITY))

    def stage(self,store,stage,profile="p"):
        decision=plan(self.catalog,self.oid,stage,store.observation_snapshot(profile),self.now,MIN_DELAY)
        return store.present_a0_candidate(profile,self.oid,stage,expected_task=decision["task_id"])

    def report(self,store):
        progress={p["id"]:{"total_steps":1,"completed_steps":1,"deferred_steps":0,
                            "pending_tutor_reply":False} for p in self.phases}
        snap=report(store,"p",self.phases,progress)
        return next(x for x in snap["outcomes"] if x["outcome_id"]==self.oid)

    def test_inventory_and_private_boundary(self):
        self.assertEqual(len(self.catalog.nontext_recovery_ids),32)
        self.assertEqual(self.catalog.nontext_recovery_ids,set(BY_TASK))
        count=0
        for tid in self.catalog.nontext_recovery_ids:
            task=self.catalog.public_task(tid)
            self.assertFalse(set(task)&{"segments","criterion","role","recipe","base_task_id"})
            self.assertEqual(task["assistance"],"none")
            if task["clip_id"]:
                count+=1
                self.assertEqual(self.jobs[task["clip_id"]]["task_id"],tid)
                self.assertEqual(self.jobs[task["clip_id"]]["source_kind"],"recovery")
        self.assertEqual(count,18)

    def test_missing_reserve_audio_cannot_spend_exposure_and_report_uses_actual_variant(self):
        original,reserve=self.catalog.stage_task_ids(self.oid,"initial")
        store=self.store(audio=self.audio([original]))
        attempt=self.stage(store,"initial")
        store.skip_standalone("p",attempt["attempt_id"],assisted=False)
        self.now+=RETRY_DELAY
        state=self.report(store)
        self.assertTrue(state["runtime_blocked"])
        self.assertEqual(state["initial"]["availability"],"runtime_blocked")
        self.assertIn("reviewed_clip",state["initial"]["missing"])
        with self.assertRaisesRegex(ValueError,"Reviewed clip"):
            self.stage(store,"initial")
        self.assertEqual(len(store.observation_snapshot("p")),1)
        # A reviewed reserve does not authorize the original or vice versa.
        store=self.store(audio=self.audio([reserve]))
        self.assertFalse(store.readiness(self.oid,"initial",task_id=original)["ready"])
        self.assertTrue(store.readiness(self.oid,"initial",task_id=reserve)["ready"])
        self.assertEqual(self.report(store)["initial"]["availability"],"ready")
        retry=self.stage(store,"initial")
        self.assertEqual(retry["task"]["id"],reserve)
        playback=store.begin_playback("p",retry["attempt_id"])
        self.now+=timedelta(seconds=1)
        store.finish_playback("p",retry["attempt_id"],playback["playback_id"],completed=True)
        ratings=grade(self.catalog,reserve,"N-I-N-A",self.fail)["ratings"]
        store.record_evidence("p",retry["attempt_id"],artifacts={"written_response":"N-I-N-A"},
                                ratings=ratings,assisted=False,reviewer="fixture")
        self.assertEqual(len(store.observation_snapshot("p")),2)
        self.assertTrue(self.report(store)["initial"]["independent_candidate"])
        self.assertEqual(self.report(store)["delayed"]["availability"],"not_due")
        with store._connection() as db:
            pins={r["key"]:r["value"] for r in db.execute("SELECT key,value FROM meta")}
        self.assertEqual(pins["a0_nontext_recovery_bank_sha256"],self.catalog.nontext_recovery_bank_sha256)
        self.assertNotIn("a0_recovery_bank_sha256",pins)
        # Existing v1 text pin can coexist with the non-text pin.
        with store._transaction() as db:
            db.execute("INSERT INTO meta VALUES (?,?)",("a0_recovery_bank_sha256",self.catalog.recovery_bank_sha256))
        self.assertEqual(len(self.store().observation_snapshot("p")),2)
        with store._transaction() as db:
            db.execute("UPDATE meta SET value=? WHERE key='a0_nontext_recovery_bank_sha256'",("0"*64,))
        with self.assertRaisesRegex(ValueError,"explicit migration"):
            self.store()

    def test_identical_audio_under_another_id_does_not_create_fresh_exposure(self):
        original,reserve=self.catalog.stage_task_ids(self.oid,"initial")
        store=self.store(audio=self.audio([original,reserve],identical=True))
        first=self.stage(store,"initial")
        playback=store.begin_playback("p",first["attempt_id"])
        self.now+=timedelta(seconds=1)
        store.finish_playback("p",first["attempt_id"],playback["playback_id"],completed=True)
        store.skip_standalone("p",first["attempt_id"],assisted=False)
        self.now+=RETRY_DELAY
        with self.assertRaisesRegex(ValueError,"reuses audio"):
            self.stage(store,"initial")
        self.assertEqual(len(store.observation_snapshot("p")),1)

    def test_damaged_reserve_wav_does_not_spend_attempt(self):
        original,reserve=self.catalog.stage_task_ids(self.oid,"initial")
        store=self.store(audio=self.audio([original,reserve]))
        first=self.stage(store,"initial")
        store.skip_standalone("p",first["attempt_id"],assisted=False)
        self.now+=RETRY_DELAY
        (self.root/(self.catalog.public_task(reserve)["clip_id"]+".wav")).write_bytes(b"damaged")
        with self.assertRaisesRegex(ValueError,"asset changed"):
            self.stage(store,"initial")
        self.assertEqual(len(store.observation_snapshot("p")),1)

    def test_legacy_acoustic_capabilities_do_not_enable_new_oral_reserve(self):
        oid="en.a0.speaking.01.o03"
        _,reserve=self.catalog.stage_task_ids(oid,"initial")
        legacy=UnifiedExposureStore(self.path,self.catalog,clock=lambda:self.now,
            capabilities=("speech_recording","turn_history","acoustic_or_human_review"))
        readiness=legacy.readiness(oid,"initial",task_id=reserve)
        self.assertFalse(readiness["ready"])
        self.assertIn(CAPABILITY,readiness["missing"])

    def test_spoken_retry_and_retention_use_new_roles_no_acoustic_review(self):
        self.oid="en.a0.speaking.01.o03"
        store=self.store()
        first=self.stage(store,"initial")
        store.skip_standalone("p",first["attempt_id"],assisted=False)
        self.now+=RETRY_DELAY
        retry=self.stage(store,"initial")
        tid=retry["task"]["id"]
        self.assertEqual(resolve_cue(tid,0,""),"Where are you from?")
        answer="I'm from Spain. And you?"
        turns=[{"role":"interlocutor","text":"Where are you from?"},
               {"role":"learner","text":answer},
               {"role":"interlocutor","text":closing_cue(tid,answer)}]
        self.assertEqual(turns[-1]["text"],"I'm from Poland.")
        ratings=dict.fromkeys(dimensions(self.catalog.scorer_reference(tid)),"demonstrated")
        store.record_spoken_content("p",retry["attempt_id"],turns=turns,recordings=[pcm(12)],
                                    ratings=ratings,assisted=False,reviewer=POLICY+":fixture")
        self.now+=MIN_DELAY
        delayed=self.stage(store,"delayed")
        self.assertNotEqual(delayed["task"]["id"],retry["task"]["id"])
        # Delayed failure requires another fresh variant, not the initial key.
        store.skip_standalone("p",delayed["attempt_id"],assisted=False)
        self.now+=RETRY_DELAY
        again=self.stage(store,"delayed")
        tid=again["task"]["id"]
        response="I'm twenty-one. And you?"
        turns=[{"role":"interlocutor","text":resolve_cue(tid,0,"")},
               {"role":"learner","text":response},
               {"role":"interlocutor","text":closing_cue(tid,response)}]
        self.assertEqual(turns[0]["text"],"How old are you?")
        self.assertEqual(validate_turns(again["task"],turns),[response])
        store.record_spoken_content("p",again["attempt_id"],turns=turns,recordings=[pcm(13)],
                                    ratings=dict.fromkeys(dimensions(self.catalog.scorer_reference(tid)),"demonstrated"),
                                    assisted=False,reviewer=POLICY+":fixture")
        observations=store.observation_snapshot("p")
        self.assertTrue(valid_pair(observations[1],observations[3],MIN_DELAY))
        self.assertTrue(self.report(store)["paired_candidate"])

    def test_closed_reserve_grades_cannot_accept_extra_symbols_or_old_answers(self):
        def never_model(*args):
            self.fail("Closed reserve must not call provider")
        tid=lambda suffix:"recovery.en.a0."+suffix+".v1"
        for suffix,correct,incorrect,rating in (
            ("listening.01.o01.initial","N-I-N-A","Liam","not_demonstrated"),
            ("listening.01.o02.initial","17,50,82","17,50,82,9","ungraded"),
            ("listening.01.o02.delayed","19 70 46","-19 70 46","ungraded"),
            ("phonology.01.o02.delayed","name come","come name","not_demonstrated"),
            ("phonology.02.o01.initial","teeth west sheep","teethe west sheep","partial"),
            ("listening.02.o03.delayed",2,1,"not_demonstrated")):
            self.assertEqual(set(grade(self.catalog,tid(suffix),correct,never_model)["ratings"].values()),{"demonstrated"})
            self.assertEqual(set(grade(self.catalog,tid(suffix),incorrect,never_model)["ratings"].values()),{rating})
        self.assertEqual(ACTION_OPTIONS[tid("listening.02.o03.delayed")][0][2],"Послушать")


if __name__=="__main__":
    unittest.main()
