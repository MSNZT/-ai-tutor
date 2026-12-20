"""Метрики человеческой панели: без загрузок и моделей."""
from pathlib import Path
import sys
import unittest
from tempfile import TemporaryDirectory
import json
from unittest.mock import patch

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
        old.pop("grouping")
        self.assertTrue(replay.compatible_panel_identity(old))
        old["revision"]="different"
        self.assertFalse(replay.compatible_panel_identity(old))

    def test_read_ids_are_opaque(self):
        rows=[dict(id="rus-reader-A1-example",language="rus-eng",speaker="A",
                   text="Можно сказать **Hi**?",duration=1.5,file_name="audio/rus/a.wav"),
              dict(id="rus-reader-B-example",language="rus-eng",speaker="B",
                   text="Можно сказать Hi?",duration=1.3,file_name="audio/rus/b.wav")]
        with TemporaryDirectory() as d:
            p=Path(d)/"metadata.jsonl"
            p.write_text("\n".join(json.dumps(r,ensure_ascii=False) for r in rows),encoding="utf-8")
            parsed=replay.human_metadata(p)
        self.assertEqual(len(parsed),2)
        self.assertEqual(parsed[0]["group"],parsed[1]["group"])
        self.assertEqual(parsed[0]["remote"],"read/test/audio/rus/a.wav")
        with patch.dict(replay.cs.MINIMUM,{"test":2}):
            selected=replay.select_human(parsed,count=2)
        self.assertEqual(len(selected),2)
        self.assertEqual({r["speaker"] for r in selected},{"A","B"})
