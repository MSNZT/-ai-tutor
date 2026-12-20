"""Контракты синтетического теста, без загрузки моделей."""
from pathlib import Path
import tempfile
import sys
import unittest

import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from course_stt_codeswitch import (ARMS, PLAN, PROMPTS, compare, pattern,
                                   score, pcm16, save_wav, read_wav)
from course_stt_quality import file_sha


def response(text):
    return dict(text=text,output=text,language=None,error=None,changes=0,retry=0,ms=10.)


class CodeswitchTests(unittest.TestCase):
    def test_plan_covers_all_switch_directions_and_wrong_forms(self):
        self.assertEqual(len(PLAN),42)
        self.assertEqual(len({c[0] for c in PLAN}),42)
        self.assertEqual(sum(c[1] not in ("en","ru","noise") for c in PLAN),28)
        self.assertGreaterEqual(sum(c[3] is not None for c in PLAN),5)
        for cid,group,ref,_ in PLAN:
            if group not in ("multi","noise"):
                self.assertEqual(pattern(ref),group.split("-"),cid)
        self.assertIsNone(PROMPTS["baseline"])
        for prompt in list(PROMPTS.values())[1:]:
            self.assertNotIn("Alex",prompt)
            self.assertNotIn("Am I",prompt)

    def test_script_words_order_and_grammar(self):
        ref = "Как переводится Am I Alex?"
        good = score(ref,None,response(ref))
        bad = score(ref,None,response("Как переводится I am Alex?"))
        self.assertTrue(good["exact"])
        self.assertFalse(bad["exact"])
        self.assertFalse(bad["en_exact"])
        self.assertGreater(bad["en_edits"],0)
        ref = "Я сказал I is Alex."
        wrong = score(ref,"I am Alex",response("Я сказал I am Alex."))
        self.assertTrue(wrong["correction"])
        self.assertFalse(wrong["exact"])

    def test_pattern_and_noise(self):
        row = score("Что значит Hi?",None,response("Что значит хай?"))
        self.assertFalse(row["pattern_exact"])
        self.assertFalse(row["en_exact"])
        self.assertTrue(score("",None,response("Hello"))["noise_output"])

    def test_all_arms_receive_identical_pcm_and_silence_is_skipped(self):
        captured = []
        def dummy(audio,arm):
            captured.append((arm,audio.tobytes()))
            return response("Hi")
        _,_,flat = compare(np.linspace(-.2,.2,16000,dtype=np.float32),dummy,1)
        self.assertFalse(flat)
        self.assertEqual([c[0] for c in captured],list(ARMS[1:]+ARMS[:1]))
        self.assertEqual(len({c[1] for c in captured}),1)
        captured.clear()
        rows,_,flat = compare(np.zeros(32000,dtype=np.float32),dummy,0)
        self.assertTrue(flat)
        self.assertEqual(captured,[])
        self.assertTrue(all(not r["text"] for r in rows.values()))

    def test_wav_is_same_pcm_and_hash_checked(self):
        pcm = pcm16(np.array([0.,.3,.6,-.6,-.3,0.],dtype=np.float32),48000)
        self.assertEqual(len(pcm),2)
        self.assertEqual(int(pcm[0]),9830)
        self.assertEqual(int(pcm[1]),-9830)
        with tempfile.TemporaryDirectory() as path:
            p = Path(path)/"clip.wav"
            save_wav(p,pcm)
            audio = read_wav(p,file_sha(p))
            np.testing.assert_array_equal(audio,pcm.astype(np.float32)/32768.)
            with self.assertRaises(ValueError):
                read_wav(p,"wrong")


if __name__ == "__main__":
    unittest.main()
