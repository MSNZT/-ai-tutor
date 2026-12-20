"""Метрики человеческой панели: без загрузок и моделей."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import course_stt_human_cs_replay as replay


class HumanReplayTests(unittest.TestCase):
    def test_metrics(self):
        ref="Можно сказать Hi?"
        def scored(hyp):
            return replay.score(ref,None,dict(text=hyp,output=hyp,error=None,retry=0,ms=100.))
        m=replay.metrics([scored(ref),scored("Можно сказать хай?")])
        self.assertEqual(m["n"],2)
        self.assertEqual(m["exact"],1)
        self.assertEqual(m["wer"],16.67)
        self.assertEqual(m["en_wer"],50.)
        self.assertIsNone(replay.metrics([])["p95_ms"])

    def test_human_split(self):
        self.assertEqual(replay.ROOT,"read/test")
        self.assertEqual(replay.cs.LICENSE,"CC-BY-NC-4.0")
