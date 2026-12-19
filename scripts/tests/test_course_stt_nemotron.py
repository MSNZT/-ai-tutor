"""Модель-независимые регрессии; запуск только владельцем."""
from pathlib import Path
import copy
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from course_stt_nemotron import ARM, PAD, decode_offline, groups, row_from_text, screen, stream_ids
from course_stt_quality import score


def case(rid, subset, reference, baseline, candidate, label="short_isolated_en",
         target="", kind="verbatim"):
    ref = dict(id=rid, subset=subset, slice=label, seconds=1.,
               scoring=kind, reference=reference, target=target)
    return dict(id=rid, flat=False, scores={
        "baseline": score(ref, row_from_text(baseline, 10., PAD)),
        ARM: score(ref, row_from_text(candidate, 10., PAD))})


class NemotronGateTests(unittest.TestCase):
    def cases(self):
        return [case("h", "holdout", "Hi", "High", "Hi"),
                case("l", "live", "Am I Sam", "Am I Sam", "Am I Sam")]

    def test_gain_without_regression_allows_only_probe(self):
        d = screen(groups(self.cases()))
        self.assertEqual(d["status"], "stream_probe_allowed")
        self.assertFalse(d["product_switch"])

    def test_regression_in_russian_is_not_hidden_by_english_gain(self):
        cases = self.cases() + [
            case("ru", "holdout", "Привет", "Привет", "Пока", label="cv6_short_ru")]
        self.assertEqual(screen(groups(cases))["status"], "stop")

    def test_wrong_response_not_corrected(self):
        ref = case("wrong", "live", "Am I Sam", "Am I Sam", "I am Sam", target="I am Sam")
        self.assertEqual(ref["scores"][ARM]["false_accept"], 1)
        self.assertEqual(screen(groups(self.cases() + [ref]))["status"], "stop")

    def test_noise_and_silence(self):
        def forbidden(_):
            self.fail("Flat PCM не должен отправляться в модель")
        row, _, flat = decode_offline(np.zeros(16000, dtype=np.float32), forbidden)
        self.assertTrue(flat)
        self.assertEqual(row["output"], "")
        noise = case("noise", "holdout", "", "", "Hi", label="noise", kind="noise")
        self.assertEqual(screen(groups(self.cases() + [noise]))["status"], "stop")

    def test_equal_input_and_no_expected_phrase(self):
        x = np.linspace(-.1, .1, 2000, dtype=np.float32)
        got = []
        def decode(pcm):
            got.append(pcm)
            return "Am I Sam"
        row, _, flat = decode_offline(x, decode)
        self.assertFalse(flat)
        self.assertEqual(len(got[0]), len(x) + 2 * PAD)
        self.assertTrue(np.all(got[0][:PAD] == 0))
        self.assertEqual(row["output"], "Am I Sam")
        self.assertIsNone(row["language"])

    def test_stream_selection_independent_of_answers(self):
        records = [dict(id=str(i), subset="holdout", slice="cv6_medium_ru", seconds=8,
                        reference="private") for i in range(10)]
        flats = {r["id"]: False for r in records}
        selected = stream_ids(records, flats)
        self.assertEqual(len(selected), 2)
        changed = copy.deepcopy(records)
        for r in changed:
            r["reference"] = "other"
        self.assertEqual(selected, stream_ids(changed, flats))


if __name__ == "__main__":
    unittest.main()
