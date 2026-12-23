"""Readiness checks separate candidates from actual runtime-admitted recordings."""
import json
import math
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import wave

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from audio_assets import recording_queue,digest,REVIEW_CHECKS
from a0_audio_readiness import readiness


class AudioReadinessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.queue=recording_queue(ROOT)
        cls.jobs=[j for j in cls.queue["jobs"] if j["level"]=="A0"]

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.wave=self.root/"fixture.wav"
        with wave.open(str(self.wave),"wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(b"".join(struct.pack("<h",int(2000*math.sin(2*math.pi*220*i/16000)))
                                   for i in range(1600)))

    def row(self,job,status):
        return {"clip_id":job["clip_id"],"script_sha256":job["script_sha256"],"path":self.wave.name,
                "sha256":digest(self.wave.read_bytes()),"source_kind":"offline_tts","source":"fixture",
                "license":"fixture","settings":"fixture","voices":{"A":"fixture"},
                "review":{"status":status,"reviewer":"fixture","review_date":"fixture","notes":"fixture",
                          "checks":{key:status=="passed" for key in REVIEW_CHECKS}}}

    def write(self,name,assets,version=None):
        data={"schema_version":1,"course_version":version or self.queue["course_version"],"assets":assets}
        (self.root/name).write_text(json.dumps(data),encoding="utf-8")

    def test_empty_and_pending_do_not_unlock_diagnostics(self):
        report=readiness(ROOT,self.root)
        self.assertEqual(report["planned"],51)
        self.assertEqual(len(report["missing_reviewed"]),51)
        self.assertFalse(report["all_recordings_admitted_and_distinct"])
        self.assertEqual([report["summary"][key]["planned"] for key in (
            "practice","diagnostic","recovery")],[15,18,18])
        j=next(j for j in self.jobs if j["source_kind"]=="assessment")
        self.write("index.json",[self.row(j,"pending")])
        report=readiness(ROOT,self.root)
        self.assertEqual(report["summary"]["diagnostic"]["candidate"]["pending"],1)
        self.assertEqual(report["summary"]["diagnostic"]["admitted"],0)
        self.write("reviewed.json",[self.row(j,"pending")])
        report=readiness(ROOT,self.root)
        self.assertEqual(report["reviewed_index"],"invalid")
        self.assertEqual(report["summary"]["diagnostic"]["admitted"],0)

    def test_exported_approval_and_tamper_invalidates_entire_index(self):
        j=next(j for j in self.jobs if j["source_kind"]=="assessment")
        row=self.row(j,"passed")
        self.write("index.json",[row])
        self.write("reviewed.json",[row])
        report=readiness(ROOT,self.root)
        self.assertEqual(report["summary"]["diagnostic"]["admitted"],1)
        self.assertEqual(report["reviewed_index"],"current")
        self.wave.write_bytes(b"tamper")
        report=readiness(ROOT,self.root)
        self.assertEqual(report["reviewed_index"],"invalid")
        self.assertEqual(len(report["missing_reviewed"]),51)

    def test_stale_and_duplicate_independent_clips_are_not_ready(self):
        js=[j for j in self.jobs if j["source_kind"]!="audio_unit"][:2]
        self.write("reviewed.json",[self.row(j,"passed") for j in js])
        report=readiness(ROOT,self.root)
        self.assertEqual(report["duplicate_diagnostic_wave_groups"],[sorted(j["clip_id"] for j in js)])
        self.assertFalse(report["all_recordings_admitted_and_distinct"])
        self.write("reviewed.json",[self.row(js[0],"passed")],version="old")
        report=readiness(ROOT,self.root)
        self.assertEqual(report["reviewed_index"],"invalid")
        self.assertEqual(len(report["missing_reviewed"]),51)


if __name__=="__main__":
    unittest.main()
