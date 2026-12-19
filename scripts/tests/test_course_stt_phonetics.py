"""Детерминированные контракты, без загрузки модели или запуска браузера."""
import sys
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"scripts"))
from course_stt_phonetics import PLAN, paired_summary, score, select_controls


class PhoneticTests(unittest.TestCase):
    def test_balanced_repetitions(self):
        pairs=[(p["variant"],p["wait_ms"],p["repeat"]) for p in PLAN
               if p["variant"] in ("em_like","am_like")]
        self.assertEqual(len(pairs),8)
        self.assertEqual(set(pairs),{(v,w,r) for v in ("em_like","am_like")
                                    for w in (0,600) for r in (1,2)})
        self.assertTrue(any(p["kind"]=="noise" for p in PLAN))
        self.assertTrue(any(p["variant"]=="letters" for p in PLAN))

    def test_never_correct_word_order_or_letters(self):
        self.assertTrue(score("Am I Alex?","Am I Alex.","verbatim","recognized")["exact"])
        for wrong in ("I am Alex","M I Alex","M A Alex",""):
            self.assertFalse(score("Am I Alex?",wrong,"verbatim","recognized")["exact"])
        self.assertIsNone(score("Am I Alex","Am I Alex","unscored","recognized")["exact"])
        self.assertIsNone(score("Am I Alex","","verbatim","technical_error")["exact"])
        self.assertTrue(score("","Hi","noise","recognized")["noise_output"])

    def test_pair_requires_two_scored_members(self):
        indices=[i for i,p in enumerate(PLAN) if p["wait_ms"]==0 and p["repeat"]==1
                 and p["variant"] in ("em_like","am_like")]
        rows=[dict(case_id=indices[0],source="phone",exact=False)]
        self.assertFalse(paired_summary(rows)[0]["comparable"])
        rows.append(dict(case_id=indices[1],source="phone",exact=True))
        self.assertTrue(paired_summary(rows)[0]["comparable"])

    def test_human_controls_use_whole_words_no_reused_hash(self):
        def row(i,text,seconds=2,source="common_voice_spontaneous_6.0"):
            return dict(id=str(i),sha256=str(i),reference=text,seconds=seconds,
                        source=source,language="en")
        rows=[row(1,"Am I here"),row(2,"Am I wrong"),row(3,"I am here"),
              row(4,"This is him"),row(5,"Hi"),row(6,"Hi",source="tts"),
              row(7,"Can I?",seconds=20),row(8,"I'm here")]
        picked,coverage=select_controls(rows)
        self.assertEqual(coverage["am_i"]["selected"],2)
        self.assertEqual(coverage["hi"]["candidates"],1)
        self.assertEqual(coverage["can_i"]["selected"],0)
        self.assertEqual({r["id"] for r in picked},{"1","2","3","5","8"})


if __name__=="__main__":
    unittest.main()
