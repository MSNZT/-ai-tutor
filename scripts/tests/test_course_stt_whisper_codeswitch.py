"""Контракты сравнения без MLX/весов; запускает владелец при необходимости."""
from pathlib import Path
import sys
import unittest

import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from course_stt_whisper_codeswitch import (MODELS, SETTINGS, decode_row, aggregate)
from course_stt_codeswitch import score


class WhisperCodeswitchTests(unittest.TestCase):
    def test_only_multilingual_models_and_no_oracle(self):
        self.assertEqual(set(MODELS),{"small","medium","large-v2","large-v3","turbo"})
        self.assertTrue(all(".en" not in repo for repo,_ in MODELS.values()))
        self.assertIsNone(SETTINGS["language"])
        self.assertIsNone(SETTINGS["initial_prompt"])
        self.assertEqual(SETTINGS["task"],"transcribe")
        self.assertEqual(SETTINGS["temperature"],0.)
        self.assertFalse(SETTINGS["condition_on_previous_text"])

    def test_input_reaches_decoder_without_text_or_language(self):
        audio = np.linspace(-.2,.2,16000,dtype=np.float32)
        calls = []
        def dummy(wave):
            calls.append(wave)
            return {"text":"Как переводится Am I Alex?","language":"ru"}
        row = decode_row(audio,False,dummy)
        self.assertIs(calls[0],audio)
        self.assertEqual(row["text"],row["output"])
        self.assertEqual(row["language"],"ru")
        self.assertEqual(row["retry"],0)
        self.assertTrue(score("Как переводится Am I Alex?",None,row)["exact"])

    def test_flat_skips_model_and_foreign_is_preserved_in_raw(self):
        def forbidden(_):
            self.fail("Модель вызвана на flat")
        silence = decode_row(np.zeros(32000,dtype=np.float32),True,forbidden)
        self.assertEqual(silence["output"],"")
        noisy = decode_row(np.ones(4,dtype=np.float32),False,
                           lambda _:{"text":"你好","language":"zh"})
        self.assertEqual(noisy["text"],"你好")
        self.assertEqual(noisy["output"],"")
        self.assertTrue(score("",None,noisy)["noise_output"])

    def test_failed_calls_are_not_silent_success(self):
        def bad(_):
            raise RuntimeError("model error")
        row = decode_row(np.ones(4,dtype=np.float32),False,bad)
        self.assertEqual(row["error"],"RuntimeError")
        self.assertFalse(score("Hi",None,row)["exact"])
        self.assertTrue(score("Hi",None,row)["error"])

    def test_partial_model_and_pairwise_counts(self):
        def scored(ref,hyp):
            return score(ref,None,dict(text=hyp,output=hyp,error=None,retry=0,ms=10.))
        rows = [
            dict(group="ru-en",scores={"qwen-baseline":scored("Как Am I","Как М И"),
                 "whisper-small":scored("Как Am I","Как Am I")}),
            dict(group="ru-en",scores={"qwen-baseline":scored("Как Hi","Как Hi")}),
        ]
        s = aggregate(rows,["qwen-baseline","whisper-small"])["mixed"]
        self.assertEqual(s["qwen-baseline"]["n"],2)
        self.assertEqual(s["whisper-small"]["n"],1)
        self.assertEqual(s["whisper-small"]["exact_gains"],1)
        self.assertEqual(s["whisper-small"]["exact_losses"],0)


if __name__=="__main__":
    unittest.main()
