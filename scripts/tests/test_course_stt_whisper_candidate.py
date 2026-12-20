"""Парность кандидата при прерывании, без запуска модели."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import course_stt_whisper_candidate as candidate


class CandidateTests(unittest.TestCase):
    def test_partial_panel(self):
        ref=dict(id="a",subset="live",slice="short_natural_en",seconds=1.,
                 reference="Hi",target="Hi",scoring="verbatim")
        row=dict(text="Hi",output="Hi",language="en",ms=100.,retry=0,
                 error=None,changes=0,gain=1.,pad=0)
        baseline=candidate.score(ref,row)
        new=dict(baseline,noise_raw_nonempty=0,noise_punctuation_only=0)
        a=dict(id="a",flat=False,scores={"baseline":baseline,candidate.ARM:new})
        b=dict(id="b",flat=False,scores={"baseline":dict(baseline,id="b")})
        m=candidate.aggregate([a,b])["quality/all"]
        self.assertEqual(m["metrics"]["baseline"]["n"],1)
        self.assertEqual(m["metrics"][candidate.ARM]["n"],1)
        self.assertEqual(m["paired"][candidate.ARM]["exact_losses"],0)
