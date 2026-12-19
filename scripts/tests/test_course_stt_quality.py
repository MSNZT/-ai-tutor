"""Model-free invariants, not a speech-quality claim. Run on Mac."""
from pathlib import Path
import tempfile
import sys
import unittest
import numpy as np
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"scripts"))
from course_stt_quality import (decode_arms, policy_rows, score, aggregate,
                                recommendation, gates, choose, production_pcm,
                                checked_audio, POLICIES)
from course_stt_record import material, CASES

def attempt(text, lang="English", *, ms=100., error=None):
    return dict(text=text,language=lang,ms=ms,error=error,changes=0,gain=1.,pad=1600)

def all_rows(neutral,masked):
    return dict(neutral=neutral,header=masked,**{"header-script":masked,"header-pad":masked,"header-pad-level":masked})

def ref(text,target="",kind="verbatim",sid="sample",subset="holdout",label="short_en"):
    return dict(id=sid,subset=subset,slice=label,scoring=kind,reference=text,target=target,seconds=1.)

class QualityTests(unittest.TestCase):
    def test_baseline_parity_preserves_valid_text_even_foreign_tag(self):
        rows=policy_rows(all_rows(attempt("Hello","Spanish"),attempt("","English")))
        self.assertEqual(rows["baseline"]["output"],"Hello")
        self.assertEqual(rows["baseline"]["retry"],0)
        self.assertEqual(rows["pair-header"]["output"],"")

    def test_baseline_only_foreign_script_recovers_and_sums_latency(self):
        rows=policy_rows(all_rows(attempt("你好","Chinese",ms=100),attempt("Hi",ms=120)))
        self.assertEqual(rows["baseline"]["output"],"Hi")
        self.assertEqual(rows["baseline"]["ms"],220)
        self.assertEqual(rows["baseline"]["retry"],1)
        rows=policy_rows(all_rows(attempt("你好","Chinese"),attempt("",error="MockError")))
        self.assertEqual(rows["baseline"]["output"],"")
        self.assertEqual(rows["baseline"]["error"],"MockError")

    def test_wrong_form_not_corrected_and_noise_is_not_speech(self):
        wrong=ref("Am I Sam?","I am Sam")
        p=policy_rows(all_rows(attempt("Am I Sam?"),attempt("I am Sam")))
        self.assertEqual(score(wrong,p["baseline"])["exact"],1)
        self.assertEqual(score(wrong,p["pair-script"])["false_accept"],1)
        self.assertEqual(score(ref("","",kind="noise"),p["baseline"])["noise_output"],1)
        ood=score(ref("hola",kind="outside"),p["pair-script"])
        self.assertEqual(ood["outside_pair"],1)
        self.assertEqual(ood["outside_changed"],1)

    def test_prompt_and_proxy_separate_from_verbatim(self):
        row=policy_rows(all_rows(attempt("Hi"),attempt("Hi")))["baseline"]
        for kind in ("prompt","proxy","unscored","outside"):
            s=score(ref("Hi",kind=kind),row)
            self.assertEqual(s["exact_n"],0)
            self.assertEqual(s["words"],0)
        self.assertEqual(score(ref("Hi",kind="prompt"),row)["prompt_match"],1)
        self.assertEqual(score(ref("Hi",kind="proxy"),row)["proxy_words"],1)

    def test_decoder_boundary_no_target_and_flat_no_generation(self):
        calls=[]
        def decode(pcm,mode):
            calls.append((len(pcm), mode))
            return "Hi","English",0
        r,sig,flat=decode_arms(np.zeros(16000,dtype=np.float32),decode,forced=True)
        self.assertFalse(calls);self.assertTrue(flat);self.assertEqual(r["neutral"]["text"],"")
        x=np.tile(np.array([.005,-.005],dtype=np.float32),8000)
        r,sig,flat=decode_arms(x,decode,forced=True)
        self.assertFalse(flat);self.assertEqual(len(calls),7)
        self.assertEqual(dict((mode,n) for n,mode in calls)["header"],19200)
        self.assertEqual(dict((mode,n) for n,mode in calls)["header-pad"],25600)
        self.assertGreater(r["header-pad-level"]["gain"],1)
        self.assertEqual(r["header-pad-level"]["gain"],3.)
        self.assertEqual(r["neutral"]["text"],"Hi")
        calls.clear()
        decode_arms(np.tile(x,5),decode,forced=True)
        self.assertEqual({m for n,m in calls},{"neutral","header","header-script"})

    def test_calibration_selects_not_holdout_or_forced(self):
        cases=[]
        for subset,b,a in (("calibration","A","Hi"),("holdout","Hi","A")):
            r=ref("Hi",sid=subset,subset=subset)
            rows=policy_rows(all_rows(attempt(b),attempt(a)))
            cases.append({"flat":False,"scores":{k:score(r,v) for k,v in rows.items()}})
        metrics,paired=aggregate(cases)
        candidate=recommendation(metrics,paired)
        self.assertIn(candidate["candidate"],POLICIES[1:])
        verdict=gates(metrics,paired,candidate["candidate"])
        self.assertEqual(verdict["status"],"not_accepted")
        self.assertIn("Регрессия общего WER",verdict["failed"])
        self.assertFalse(verdict["product_switch"])

    def test_select_round_robin_and_audio_path_boundary(self):
        rows=[{"id":f"{n}-{i}","group":str(n)} for n in range(3) for i in range(5)]
        self.assertEqual(len({r["group"] for r in choose(rows,3,cap=1)}),3)
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/"audio").mkdir()
            with self.assertRaises(ValueError):checked_audio(root,{"file":"../evil.wav","id":"x","sha256":"a"*64})

    def test_live_human_review_keeps_verbatim_and_no_duplicate(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/"audio").mkdir()
            index=next(i for i,c in enumerate(CASES) if c[0]=="Am I Sam?")
            r=material(p,"example",index,b"\x00\x01"*4000,"Am I Sam?")
            self.assertEqual(r["reference"],"Am I Sam?")
            self.assertEqual(r["target"],"I am Sam")
            self.assertEqual(r["scoring"],"verbatim")
            self.assertEqual(r["seconds"],.25)
            with self.assertRaises(ValueError):material(p,"example",index,b"\x00\x01"*4000,"Am I Sam?")
            noise=next(i for i,c in enumerate(CASES) if c[2]=="noise")
            with self.assertRaises(ValueError):material(p,"example",noise,b"\x00\x01"*4000,"Hello")
if __name__=="__main__":unittest.main()
