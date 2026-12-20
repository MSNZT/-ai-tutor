"""Модель-независимые контракты целевого аудита."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from course_stt_whisper_human import select, group_labels, aggregate, row_settings, CHECKPOINTS
from course_stt_quality import score


def metric(cid,kind,ref,hyp,sub="holdout",label="mixed_natural_proxy_nc"):
    return score(dict(id=cid,subset=sub,slice=label,scoring=kind,reference=ref,target="",seconds=2.),
                 row_settings(dict(text=hyp,output=hyp,language=None,ms=10.,retry=0,error=None),False))


class WhisperHumanTests(unittest.TestCase):
    def test_select_does_not_depend_on_answers(self):
        rows = [dict(id=str(i),subset="holdout",slice="cv6_short_ru") for i in range(12)]
        rows += [dict(id="mixed",subset="holdout",slice="mixed_natural_proxy_nc"),
                 dict(id="live",subset="live",slice="live_mixed"),
                 dict(id="short",subset="calibration",slice="short_natural_en"),
                 dict(id="noise",subset="calibration",slice="noise_control"),
                 dict(id="outside",subset="holdout",slice="outside_es")]
        chosen = select(rows)
        ids = {x["id"] for x in chosen}
        self.assertEqual(len(chosen),8)
        self.assertTrue({"mixed","live","short","noise"}<=ids)
        self.assertNotIn("outside",ids)
        self.assertEqual(ids,{x["id"] for x in select(list(reversed(rows)))})

    def test_proxy_is_never_verbatim(self):
        b = metric("a","proxy","Как Hi","Как хи")
        c = metric("a","proxy","Как Hi","Как Hi")
        c.update(noise_raw_nonempty=0,noise_punctuation_only=0)
        s = aggregate([dict(id="a",flat=False,scores={"baseline":b,"turbo":c})])
        self.assertIn("quality/mixed_proxy",s)
        self.assertNotIn("quality/short_verbatim",s)
        m = s["quality/mixed_proxy"]["metrics"]
        self.assertEqual(m["turbo"]["exact_n"],0)
        self.assertGreater(m["baseline"]["proxy_edits"],m["turbo"]["proxy_edits"])
        self.assertEqual(m["turbo"]["proxy_wer"],0)

    def test_phone_is_separate_and_noise_counts_both(self):
        b = metric("b","noise","","",sub="phonetic_phone",label="noise")
        c = metric("b","noise","",".",sub="phonetic_phone",label="noise")
        c.update(noise_raw_nonempty=1,noise_punctuation_only=1)
        s = aggregate([dict(id="b",flat=False,scores={"baseline":b,"turbo":c})])
        self.assertNotIn("quality/all",s)
        m = s["phonetic_phone/all"]["metrics"]["turbo"]
        self.assertEqual(m["noise_output"],0)
        self.assertEqual(m["noise_punctuation_only"],1)
        self.assertEqual(m["noise_raw_nonempty"],1)
        self.assertEqual(s["phonetic_phone/all"]["paired"]["turbo"]["new_speech_empty"],0)

    def test_comparison_uses_only_two_pinned_whisper_models(self):
        self.assertEqual(set(CHECKPOINTS),{"large-v2","turbo"})
        self.assertTrue(all(len(rev)==40 for _,rev in CHECKPOINTS.values()))


if __name__=="__main__":
    unittest.main()
