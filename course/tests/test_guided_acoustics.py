import math
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from guided_acoustics import PHONES, INDEX, BLANK, align, assess, posteriors, supports, logsum, eligible_sample

def logits(*phones, strength=12):
    result=[]
    for p in ("[PAD]",)+tuple(x for p in phones for x in (p,"[PAD]")):
        row=[0.0]*len(PHONES);row[INDEX[p]]=strength
        result.append(row)
    return result

class AcousticTests(unittest.TestCase):
    def test_exact_capture_without_manual_review_is_only_formative(self):
        sample={"confirmed":True,"transcript_reviewed":False,"text":"West.","wav":b"fixture"}
        self.assertTrue(eligible_sample("West.",sample))
        self.assertTrue(eligible_sample("West.",{**sample,"transcript_reviewed":True}))
        for invalid in ({"text":"Vest."},{"confirmed":False},{"wav":None},
                        {"input_mode":"written"},{"input_mode":"question"},
                        {"stt_mask_recovered":True},{"transcript_reviewed":None}):
            self.assertFalse(eligible_sample("West.",{**sample,**invalid}))

    def test_desktop_has_no_acoustic_feedback_adapter(self):
        from guided_desktop import GuidedDesktopLesson
        self.assertFalse(hasattr(GuidedDesktopLesson,"acoustic_feedback"))

    def test_logsum_accepts_single_pass_iterators(self):
        self.assertAlmostEqual(logsum(x for x in (-2.0,-2.0)),math.log(2)-2)
        self.assertEqual(logsum(iter(())),float("-inf"))
        self.assertEqual(logsum(x for x in (float("-inf"),)),float("-inf"))

    def test_ctc_repeat_needs_blank_and_returns_spans(self):
        rows=logits("S","S")
        score,spans=align(posteriors(rows),("S","S"))
        self.assertTrue(math.isfinite(score))
        self.assertEqual(len(spans),2)
        self.assertLess(spans[0].last_frame,spans[1].first_frame)
        self.assertEqual(align(posteriors(rows[1:2]),("S","S")),(float("-inf"),()))

    def test_minimal_pairs(self):
        for target,phones in (("teeth",("T","IY","TH")),("teethe",("T","IY","DH")),
                              ("west",("W","EH","S","T")),("ship",("SH","IH","P")),
                              ("I",("AY",))):
            with self.subTest(target=target):
                result=assess(target,logits(*phones))
                self.assertEqual(result.status,"match")
                self.assertEqual(result.observed,phones)
                self.assertEqual(len(result.alignment),len(phones))

    def test_high_support_contrast_but_no_insertion_claim(self):
        result=assess("teeth",logits("T","IY","DH"))
        self.assertEqual(result.status,"cue")
        self.assertEqual(result.expected,("T","IY","TH"))
        self.assertEqual(assess("I",logits("B","AY")).status,"uncertain")
        self.assertEqual(assess("ship",logits("SH","IY","P",strength=3)).status,"uncertain")
        self.assertEqual(assess("west",logits("V","EH","S","T")).status,"cue")

    def test_bad_evidence_and_unavailable_targets(self):
        for rows in ([],[[float("nan")]*len(PHONES)],[[0.0]*len(PHONES)],logits("[UNK]"),logits("[PAD]"),[[1.0]]):
            self.assertEqual(assess("bye",rows).status,"uncertain")
        self.assertFalse(supports("unprepared conversation"))
        self.assertEqual(assess("unprepared conversation",logits("B","AY")).status,"unsupported")

    def test_pinned_export_has_43_columns_and_preserves_special_mass(self):
        self.assertEqual(len(PHONES),43)
        self.assertEqual(BLANK,40)
        self.assertEqual(PHONES[BLANK],"[PAD]")
        for special in PHONES[41:]:
            self.assertEqual(assess("bye",logits("B",special,"AY")).status,"uncertain")
        clean=logits("B","AY")
        self.assertEqual(assess("bye",clean).status,"match")
        # A competing special token lowers the posterior. Do not ignore
        # or renormalize those columns into unjustified confidence.
        for row in clean:
            row[41]=12
        self.assertEqual(assess("bye",clean).status,"uncertain")
        self.assertEqual(assess("bye",[row[:41] for row in clean]).status,"uncertain")

    def test_logit_offset_invariance(self):
        rows=logits("SH","IY","P")
        self.assertEqual(assess("sheep",rows),assess("sheep",[[x+100 for x in r] for r in rows]))

if __name__=="__main__":
    unittest.main()
