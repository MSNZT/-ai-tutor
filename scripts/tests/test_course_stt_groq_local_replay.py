"""Контракт учёта прослушанных клипов, без моделей и API."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import course_stt_groq_local_replay as replay


class ReplayTests(unittest.TestCase):
    def test_quality_slices(self):
        groups=replay.slices({1,14,18,26,27})
        self.assertEqual(groups["all_nominal"],{1,14,18,26,27})
        self.assertEqual(groups["excluding_invalid"],{1,14,18,26})
        self.assertEqual(groups["excluding_invalid_and_uncertain"],{1,14,18})
        self.assertEqual(groups["reviewed_confirmed_or_probable"],{14,18})

    def test_partial_reports_compare_only_common_ids(self):
        row=lambda i,t:replay.record(i,dict(text=t,output=t,ms=100.,retry=0,error=None))
        a={1:row(1,"Hi!"),14:row(14,"Можно сказать хай"),27:row(27,"Am I right?")}
        b={14:row(14,"Можно сказать Hi?"),27:row(27,"Am I right?"),36:row(36,"She is happy")}
        m=replay.pair_metrics(a,b)
        self.assertEqual(m["all_nominal"]["ids"],[14,27])
        self.assertEqual(m["excluding_invalid_and_uncertain"]["ids"],[14])
        self.assertEqual(m["excluding_invalid_and_uncertain"]["exact_gains"],1)
