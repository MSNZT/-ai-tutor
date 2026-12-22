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

    def test_desktop_auto_cue_requires_phonetic_binding_and_never_persists(self):
        from types import SimpleNamespace
        from guided_desktop import GuidedDesktopLesson
        lesson=GuidedDesktopLesson.__new__(GuidedDesktopLesson)
        events=[]; calls=[]; recorded=[]
        result=assess("West.",logits("V","EH","S","T"))
        lesson.host=SimpleNamespace(io=SimpleNamespace(
            assess_guided_pronunciation=lambda target,sample:calls.append(target) or result),
            emit=lambda event,**payload:events.append((event,payload)))
        lesson.planner=SimpleNamespace(skill_bindings={"p":SimpleNamespace(mode="phonetic_rehearsal")},
            phonetic_memory=SimpleNamespace(record=lambda sid,res:recorded.append(sid)))
        lesson.acoustic_unavailable_notified=False
        step={"kind":"model","cue":"West.","id":"p"}
        sample={"confirmed":True,"transcript_reviewed":False,"text":"West.","wav":b"fixture"}
        self.assertEqual(lesson.acoustic_feedback(step,sample),result.text)
        self.assertEqual(calls,["West."])
        self.assertEqual(recorded,[])
        self.assertEqual(events[0][0],"phoneme")
        self.assertEqual(lesson.acoustic_feedback({**step,"id":"ordinary"},sample),"")
        self.assertEqual(lesson.acoustic_feedback(step,{**sample,"stt_mask_recovered":True}),"")
        self.assertEqual(calls,["West."])
        lesson.acoustic_feedback(step,{**sample,"transcript_reviewed":True})
        self.assertEqual(recorded,["p"])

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
