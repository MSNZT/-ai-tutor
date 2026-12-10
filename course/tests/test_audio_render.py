import sys
import tempfile
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from audio_assets import recording_queue,inspect_wave,verify_assets
from audio_render import build_recipe,render_candidate,update_index

class RenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.queue=recording_queue(ROOT)
        cls.job=next(j for j in cls.queue["jobs"] if len({s["speaker"] for s in j["segments"]})==2)
    def recipe(self,**kwargs):
        return build_recipe(self.job,**({"model":"fixture","revision":"test","settings":{"steps":7},
            "voices":{"A":{"name":"first","sha256":"a"*64},"B":{"name":"second","sha256":"b"*64}},
            "instructions":["English instruction"]*len(self.job["segments"]),"gap_ms":100,"sample_rate":16000}|kwargs))
    def test_candidate_cache_and_separate_text(self):
        calls=[]
        def synth(text,voice,instruction,rate):
            calls.append((text,voice,instruction,rate))
            return b"\xe8\x03\x18\xfc"*800
        with tempfile.TemporaryDirectory() as d:
            first=render_candidate(self.job,self.recipe(),d,synth,license_note="fixture only")
            second=render_candidate(self.job,self.recipe(),d,synth,license_note="fixture only")
            self.assertEqual(first,second)
            self.assertEqual(len(calls),len(self.job["segments"]))
            self.assertEqual([x[0] for x in calls],[s["text"] for s in self.job["segments"]])
            self.assertTrue(all(x[2]=="English instruction" for x in calls))
            self.assertEqual(first["review"]["status"],"pending")
            self.assertGreater(inspect_wave(Path(d)/first["path"])["duration_s"],0)
            report=verify_assets(ROOT,Path(d),{"schema_version":1,"course_version":self.queue["course_version"],"assets":[first]})
            self.assertEqual(report["verified_metadata_and_wave"],0)
            self.assertIn("Human review incomplete",report["errors"][0])
            changed=render_candidate(self.job,self.recipe(gap_ms=200),d,synth,license_note="fixture only")
            self.assertNotEqual(first["path"],changed["path"])
    def test_distinct_voices(self):
        with self.assertRaisesRegex(ValueError,"distinct"):
            self.recipe(voices={"A":{"name":"first","sha256":"a"*64},"B":{"name":"second","sha256":"a"*64}})
    def test_reviewed_index_not_overwritten(self):
        with tempfile.TemporaryDirectory() as d:
            synth=lambda *args: b"\xe8\x03\x18\xfc"*800
            first=render_candidate(self.job,self.recipe(),d,synth,license_note="fixture only")
            first["review"]["status"]="passed"
            index={"schema_version":1,"course_version":self.queue["course_version"],"assets":[first]}
            other=render_candidate(self.job,self.recipe(gap_ms=200),d,synth,license_note="fixture only")
            with self.assertRaisesRegex(ValueError,"overwrite"):
                update_index(index,self.queue["course_version"],other)
            self.assertEqual(index["assets"][0]["review"]["status"],"passed")
    def test_cache_integrity(self):
        with tempfile.TemporaryDirectory() as d:
            synth=lambda *args: b"\xe8\x03\x18\xfc"*800
            first=render_candidate(self.job,self.recipe(),d,synth,license_note="fixture only")
            (Path(d)/first["path"]).write_bytes(b"bad")
            with self.assertRaisesRegex(ValueError,"integrity"):
                render_candidate(self.job,self.recipe(),d,synth,license_note="fixture only")
