import sys
import json
import tempfile
import unittest
import wave
import struct
import math
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from audio_review import AudioReview,atomic_json
from audio_assets import recording_queue,REVIEW_CHECKS,digest
from reviewed_audio import ReviewedAudio

class AudioReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.jobs=recording_queue(ROOT)
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.path=self.root/"index.json"
        wav=self.root/"fixture.wav"
        with wave.open(str(wav),"wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(b"".join(struct.pack("<h",int(2000*math.sin(2*math.pi*220*i/16000))) for i in range(16000)))
        self.raw=wav.read_bytes()
        rows=[]
        for j in self.jobs["jobs"][:2]:
            rows.append({"clip_id":j["clip_id"],"script_sha256":j["script_sha256"],"path":wav.name,"sha256":digest(self.raw),
                "source_kind":"offline_tts","source":"synthetic fixture only","license":"test only","settings":"fixture",
                "voices":{s["speaker"]:s["speaker"] for s in j["segments"]},
                "review":{"status":"pending","reviewer":"","review_date":"","notes":"fixture","checks":{k:False for k in REVIEW_CHECKS}}})
        atomic_json(self.path,{"schema_version":1,"course_version":self.jobs["course_version"],"assets":rows})
        self.w=AudioReview(ROOT,self.root,self.path)
        self.cid=rows[0]["clip_id"]
        self.checks={k:True for k in REVIEW_CHECKS}
    def submit(self,checks=None):
        return self.w.submit(self.cid,expected_sha256=digest(self.raw),reviewer="fixture",notes="synthetic test only",
                             checks=self.checks if checks is None else checks)
    def test_partial_review_export(self):
        self.assertEqual(self.submit()["status"],"passed")
        out=self.root/"approved.json"
        report=self.w.export(out,"A0")
        self.assertEqual(report["exported"],1)
        approved=json.loads(out.read_bytes())
        self.assertEqual(len(approved["assets"]),1)
        self.assertEqual(approved["assets"][0]["clip_id"],self.cid)
        self.assertTrue(ReviewedAudio(ROOT,self.root,approved).available(self.cid,self.jobs["jobs"][0]["task_id"]))
        with self.assertRaises(FileExistsError):
            self.w.export(out)
    def test_failed_checks_never_exported(self):
        self.checks["intended_prosody"]=False
        self.assertEqual(self.submit()["status"],"failed")
        self.assertEqual(self.w.export(self.root/"approved.json")["exported"],0)
    def test_no_default_or_incomplete_approval(self):
        with self.assertRaisesRegex(ValueError,"explicitly answered"):
            self.submit({})
        with self.assertRaisesRegex(ValueError,"Recording changed"):
            self.w.submit(self.cid,expected_sha256="0"*64,reviewer="fixture",notes="fixture",checks=self.checks)
    def test_changed_index_and_file(self):
        self.path.write_bytes(self.path.read_bytes()+b" ")
        with self.assertRaisesRegex(ValueError,"index changed"):
            self.submit()
        self.w=AudioReview(ROOT,self.root,self.path)
        (self.root/"fixture.wav").write_bytes(b"tamper")
        with self.assertRaisesRegex(ValueError,"hash mismatch"):
            self.submit()
