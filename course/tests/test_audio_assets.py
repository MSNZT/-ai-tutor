import sys
import json
import math
import struct
import tempfile
import unittest
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from audio_assets import recording_queue, verify_assets, digest, REVIEW_CHECKS

class AudioAssetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.queue = recording_queue(ROOT)

    def test_queue_complete_and_private(self):
        jobs = self.queue["jobs"]
        self.assertEqual(len(jobs),206)
        self.assertEqual(len({j["clip_id"] for j in jobs}),206)
        self.assertEqual(sum(j["source_kind"]=="integrated" for j in jobs),5)
        self.assertEqual(sum(j["source_kind"]=="assessment" for j in jobs),18)
        self.assertEqual(sum(j["source_kind"]=="checkpoint" for j in jobs),31)
        self.assertEqual(sum(j["source_kind"]=="delayed" for j in jobs),49)
        self.assertEqual(sum(j["source_kind"]=="recovery" for j in jobs),18)
        self.assertEqual(sum(len(j["segments"]) for j in jobs if j["source_kind"]=="audio_unit"),131)
        self.assertTrue(all(len(j["script_sha256"])==64 for j in jobs))

    def test_empty_index_reports_all_missing(self):
        with tempfile.TemporaryDirectory() as d:
            result = verify_assets(ROOT,Path(d),{"schema_version":1,"course_version":self.queue["course_version"],"assets":[]})
        self.assertEqual(result["planned"],206)
        self.assertEqual(len(result["missing"]),206)
        self.assertEqual(result["verified_metadata_and_wave"],0)

    def test_wave_integrity_and_review_metadata(self):
        # Synthetic signal is a test fixture, NOT speech or a reviewed course asset.
        job = self.queue["jobs"][0]
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"fixture.wav"
            with wave.open(str(path),"wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(16000)
                w.writeframes(b"".join(struct.pack("<h",int(2000*math.sin(2*math.pi*220*i/16000))) for i in range(16000)))
            item = {"clip_id":job["clip_id"],"script_sha256":job["script_sha256"],"path":path.name,
                    "sha256":digest(path.read_bytes()),"source_kind":"human_recording","source":"synthetic unit-test fixture",
                    "license":"test only","settings":"fixture","voices":{s["speaker"]:s["speaker"] for s in job["segments"]},
                    "review":{"status":"passed","reviewer":"fixture","review_date":"fixture","notes":"fixture",
                              "checks":{k:True for k in REVIEW_CHECKS}}}
            index = {"schema_version":1,"course_version":self.queue["course_version"],"assets":[item]}
            report = verify_assets(ROOT,Path(d),index)
            self.assertEqual(report["verified_metadata_and_wave"],1)
            self.assertEqual(len(report["missing"]),205)
            item["review"]["checks"]["script_fidelity"] = False
            self.assertEqual(verify_assets(ROOT,Path(d),index)["verified_metadata_and_wave"],0)
            item["review"]["checks"]["script_fidelity"] = True
            item["script_sha256"] = "0"*64
            self.assertIn("Script changed",verify_assets(ROOT,Path(d),index)["errors"][0])
            item["script_sha256"] = job["script_sha256"]
            item["sha256"] = "0"*64
            self.assertIn("hash mismatch",verify_assets(ROOT,Path(d),index)["errors"][0])

    def test_silence_rejected(self):
        from audio_assets import inspect_wave
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"silence.wav"
            with wave.open(str(path),"wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(16000)
                w.writeframes(b"\x00\x00"*16000)
            with self.assertRaisesRegex(ValueError,"Silent"):
                inspect_wave(path)

if __name__ == "__main__":
    unittest.main()
