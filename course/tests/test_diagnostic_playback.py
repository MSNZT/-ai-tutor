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
from reviewed_audio import ReviewedAudio
from audio_assets import recording_queue,REVIEW_CHECKS,digest

class PlaybackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d=UnifiedDiagnostic(ROOT,allow_draft=True)
        cls.queue=recording_queue(ROOT)
        cls.jobs={j["clip_id"]:j for j in cls.queue["jobs"]}
        cls.by_mode={}
        for o in cls.d.package.outcomes():
            t=cls.d.public_task(cls.d.task_id(o["id"],"initial"))
            cls.by_mode.setdefault(t["modality"],o["id"])
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.now=datetime(2026,1,1,tzinfo=timezone.utc)
        self.items=[]
        self.oid=self.by_mode["hear"]
        for mode in ("hear","hear_action","hear_say","hear_say_write"):
            if mode not in self.by_mode:
                continue
            for stage in ("initial","delayed"):
                t=self.d.public_task(self.d.task_id(self.by_mode[mode],stage))
                job=self.jobs[t["clip_id"]]
                p=self.root/(t["clip_id"]+".wav")
                # Synthetic fixture only, never a real reviewed recording.
                with wave.open(str(p),"wb") as w:
                    w.setnchannels(1)
                    w.setsampwidth(2)
                    w.setframerate(16000)
                    w.writeframes(b"".join(struct.pack("<h",int(2000*math.sin(2*math.pi*220*i/16000))) for i in range(16000)))
                self.items.append({"clip_id":job["clip_id"],"script_sha256":job["script_sha256"],"path":p.name,
                    "sha256":digest(p.read_bytes()),"source_kind":"offline_tts","source":"synthetic fixture",
                    "license":"test only","settings":"fixture","voices":{s["speaker"]:s["speaker"] for s in job["segments"]},
                    "review":{"status":"passed","reviewer":"fixture","review_date":"fixture","notes":"fixture",
                              "checks":{k:True for k in REVIEW_CHECKS}}})
        self.index={"schema_version":1,"course_version":self.queue["course_version"],"assets":self.items}
        self.audio=ReviewedAudio(ROOT,self.root,self.index)
        self.store=UnifiedExposureStore(self.root/"db.sqlite",self.d,audio=self.audio,clock=lambda:self.now,
            capabilities=("written_response","playback_log","action_response","speech_recording","acoustic_or_human_review","turn_history"))
    def start(self,oid=None):
        return self.store.present("p",oid or self.oid,"initial")
    def ratings(self,a):
        return {k:"demonstrated" for k in self.d.scorer_reference(a["task"]["id"])["dimensions"]}
    def play(self,a,speed=1.0):
        p=self.store.begin_playback("p",a["attempt_id"],speed=speed)
        self.assertTrue(p["wav"].startswith(b"RIFF"))
        self.now+=timedelta(seconds=3)
        self.store.finish_playback("p",a["attempt_id"],p["playback_id"],completed=True)
        return p
    def submit(self,a,artifacts):
        return self.store.record_evidence("p",a["attempt_id"],artifacts=artifacts,ratings=self.ratings(a),assisted=False,reviewer="fixture")
    def test_partial_index_and_tamper(self):
        self.assertTrue(self.store.readiness(self.oid,"initial")["ready"])
        t=self.d.public_task(self.d.task_id(self.oid,"initial"))
        self.assertFalse(self.audio.available(t["clip_id"],"wrong.task"))
        item=next(i for i in self.items if i["clip_id"]==t["clip_id"])
        (self.root/item["path"]).write_bytes(b"tamper")
        with self.assertRaisesRegex(ValueError,"changed"):
            self.audio.load(t["clip_id"],t["id"])
    def test_no_fake_playback_or_early_completion(self):
        a=self.start()
        with self.assertRaisesRegex(ValueError,"Completed playback"):
            self.submit(a,{"written_response":"answer"})
        p=self.store.begin_playback("p",a["attempt_id"])
        with self.assertRaisesRegex(ValueError,"expected duration"):
            self.store.finish_playback("p",a["attempt_id"],p["playback_id"],completed=True)
        with self.assertRaisesRegex(ValueError,"active playback"):
            self.store.begin_playback("p",a["attempt_id"])
        self.now+=timedelta(seconds=2)
        with self.assertRaisesRegex(ValueError,"Unknown or closed diagnostic"):
            self.store.finish_playback("other",a["attempt_id"],p["playback_id"],completed=True)
        self.store.finish_playback("p",a["attempt_id"],p["playback_id"],completed=True)
        with self.assertRaisesRegex(ValueError,"Complete modality"):
            self.submit(a,{"written_response":"answer","playback_log":"fake"})
        result=self.submit(a,{"written_response":"answer"})
        self.assertFalse(result["assisted"])
        self.assertEqual(result["mastery_status"],"not_validated")
        self.assertEqual(set(self.store.evidence_history("p",self.oid)[0]["artifact_hashes"]),set(a["task"]["requirements"]))
    def test_replay_and_speed_are_assistance(self):
        a=self.start()
        self.play(a,0.8)
        self.play(a)
        self.assertTrue(self.submit(a,{"written_response":"answer"})["assisted"])
    def test_interruption_abandon_and_isolation(self):
        a=self.start()
        p=self.store.begin_playback("p",a["attempt_id"])
        self.store.finish_playback("p",a["attempt_id"],p["playback_id"],completed=False)
        with self.assertRaisesRegex(ValueError,"Completed playback"):
            self.submit(a,{"written_response":"answer"})
        self.store.abandon("p",a["attempt_id"])
        self.assertTrue(self.store.evidence_history("p",self.oid)[0]["technical_failure"])
        self.assertEqual(self.store.evidence_history("other",self.oid),[])
        self.store.delete_profile("p")
        self.assertEqual(self.store.evidence_history("p",self.oid),[])
    def test_action_and_mixed_modalities(self):
        for mode in ("hear_action","hear_say","hear_say_write"):
            if mode not in self.by_mode:
                continue
            a=self.start(self.by_mode[mode])
            p=self.play(a)
            if mode=="hear_action":
                with self.assertRaisesRegex(ValueError,"action selection"):
                    self.submit(a,{"action_response":"A"})
                artifacts={"action_response":0}
            else:
                artifacts={"speech_recording":p["wav"],"acoustic_or_human_review":{
                    "recording_sha256":digest(p["wav"]),"reviewer":"fixture","notes":"synthetic fixture","ratings":self.ratings(a)}}
                if "written_response" in a["task"]["requirements"]:
                    artifacts["written_response"]="fixture"
            result=self.submit(a,artifacts)
            self.assertEqual(result["observation_status"],"provisional_observation")
    def test_delayed_pair_has_distinct_audio(self):
        a=self.start()
        self.play(a)
        self.submit(a,{"written_response":"answer"})
        self.now+=timedelta(days=7)
        b=self.store.present("p",self.oid,"delayed")
        self.assertNotEqual(a["task"]["clip_id"],b["task"]["clip_id"])
        self.play(b)
        self.submit(b,{"written_response":"other answer"})
        self.assertEqual(len(self.store.evidence_history("p",self.oid)),2)
