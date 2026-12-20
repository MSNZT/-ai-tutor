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


    def test_same_context_and_restored_global(self):
        before=replay.audit.CONTEXT
        calls=[]
        def fake(pcm,use_context):
            calls.append((pcm,use_context,replay.audit.CONTEXT if use_context else None))
            return "ок"
        self.assertEqual(replay.decode_qwen_prompt(fake, "pcm", "qwen-neutral"),"ок")
        self.assertEqual(replay.decode_qwen_prompt(fake, "pcm", "qwen-mixed-prompt"),"ок")
        self.assertEqual(calls,[("pcm",False,None),("pcm",True,replay.PROMPTS["mixed-prompt"])])
        self.assertEqual(replay.audit.CONTEXT,before)

    def test_previous_panel_can_resume(self):
        old=replay.source_identity()
        old["code"][Path(replay.__file__).name]=replay.PREVIOUS_PANEL_CODE_SHA
        self.assertTrue(replay.compatible_panel_identity(old))
        old["revision"]="different"
        self.assertFalse(replay.compatible_panel_identity(old))
