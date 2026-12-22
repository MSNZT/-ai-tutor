import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from audio_assets import recording_queue
from render_directions import a0_directions

class RenderDirectionTests(unittest.TestCase):
    def test_all_a0_jobs_have_specific_directions(self):
        queue=recording_queue(ROOT)
        rows=a0_directions(ROOT,queue)
        self.assertEqual(len(rows),51)
        self.assertIn("letter names",rows["clip.en.a0.listening.01.o01.1"]["instructions"][0])
        self.assertIn("one-second",rows["clip.en.a0.listening.01.o02.1"]["instructions"][0])
        self.assertEqual(rows["clip.en.a0.phonology.02.o01.1"]["gap_ms"],900)
        self.assertIn("short vowel",rows["clip.en.a0.phonology.02.o01.2"]["instructions"][2])
    def test_missing_job_rejected(self):
        queue=recording_queue(ROOT)
        queue["jobs"]=[j for j in queue["jobs"] if j["clip_id"]!="clip.en.a0.listening.01.o01.1"]
        with self.assertRaisesRegex(ValueError,"exactly"):
            a0_directions(ROOT,queue)
