"""Offline provenance and recipe tests for Qwen A0 candidate rendering."""
from copy import deepcopy
import json
import math
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/"scripts"))
from qwen_a0_renderer import QwenRenderer,comparison_spec,REQUIRED_ENGLISH
from qwen_tts_audition import MODELS,REFERENCE,MAX_TOKENS,CASES,sha256


def fixture_wave(path,rate=24000):
    with wave.open(str(path),"wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h",int(2000*math.sin(2*math.pi*220*i/rate)))
                               for i in range(rate//10)))


class QwenA0RendererTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.design=Path(tmp.name)/"design"
        self.compare=Path(tmp.name)/"compare"
        self.design.mkdir()
        self.compare.mkdir()
        self.ref=self.design/"clear.wav"
        fixture_wave(self.ref)
        self.design_report={"schema_version":1,"mode":"design","results":[{
            "id":"clear","status":"generated","file":"clear.wav","text":REFERENCE,"sha256":sha256(self.ref)}]}
        (self.design/"report.json").write_text(json.dumps(self.design_report),encoding="utf-8")
        rows=[]
        for cid,lang,text,speed in CASES:
            if cid in REQUIRED_ENGLISH:
                wav=self.compare/(cid+".wav")
                fixture_wave(wav)
                rows.append({"id":cid,"language":lang,"text":text,"requested_speed":speed,
                             "status":"generated","file":wav.name,"sha256":sha256(wav),"sample_rate":24000})
        self.report={"schema_version":1,"mode":"compare","status":"generated","model":MODELS["0.6b"],
                     "revision":"a"*40,"seed":2026,"max_tokens":MAX_TOKENS,
                     "reference":{"candidate":"clear","sha256":sha256(self.ref),"text":REFERENCE},
                     "mlx":"fixture-mlx","mlx_audio":"fixture-audio","case_count":len(rows),
                     "generated_count":len(rows),"results":rows}
        self.write()

    def write(self,report=None):
        (self.compare/"report.json").write_text(json.dumps(report or self.report),encoding="utf-8")

    def test_selected_reference_revision_and_signal_are_pinned(self):
        spec=comparison_spec(self.design,self.compare)
        self.assertEqual(spec["revision"],"a"*40)
        self.assertEqual(spec["rate"],24000)
        self.assertEqual(spec["reference"][2],sha256(self.ref))
        self.assertEqual(spec["model"],MODELS["0.6b"])
        for field,value in (("revision","main"),("status","failed"),("generated_count",0)):
            with self.subTest(field=field):
                self.write({**self.report,field:value})
                with self.assertRaises(ValueError):
                    comparison_spec(self.design,self.compare)
        self.write()
        (self.compare/"en_spelling.wav").write_bytes(b"tamper")
        with self.assertRaises(ValueError):
            comparison_spec(self.design,self.compare)

    def test_missing_english_sample_or_changed_reference_cannot_start(self):
        changed=deepcopy(self.report)
        changed["reference"]["sha256"]="b"*64
        self.write(changed)
        with self.assertRaises(ValueError):
            comparison_spec(self.design,self.compare)
        changed=deepcopy(self.report)
        changed["results"].pop()
        changed["case_count"]=changed["generated_count"]=len(changed["results"])
        self.write(changed)
        with self.assertRaises(ValueError):
            comparison_spec(self.design,self.compare)

    def test_offline_loader_and_distinct_clip_seeds(self):
        def fake_load(model,revision,download,metadata):
            self.assertFalse(download)
            self.assertEqual(revision,"a"*40)
            metadata["revision"]=revision
            return object(),object(),object()
        def fake_version(package):
            return {"mlx":"fixture-mlx","mlx-audio":"fixture-audio"}[package]
        with patch("qwen_a0_renderer.version",side_effect=fake_version),patch(
                "qwen_a0_renderer.load_local_model",side_effect=fake_load) as load:
            renderer=QwenRenderer(self.design,self.compare)
        load.assert_called_once()
        job={"clip_id":"clip.fixture.1","segments":[{"speaker":"A"}]}
        job2={**job,"clip_id":"clip.fixture.2"}
        first=renderer.recipe_fields(job)["settings"]["seed"]
        second=renderer.recipe_fields(job2)["settings"]["seed"]
        self.assertNotEqual(first,second)
        self.assertEqual(renderer.recipe_fields(job)["settings"]["seed"],first)
        with patch("qwen_a0_renderer.generate",return_value=(b"\x01\x00",24000,
                                   {"clipped_fraction":0.0})) as generate:
            renderer("A.","clear",24000)
            renderer("B.","clear",24000)
            self.assertEqual([c.kwargs["seed"] for c in generate.call_args_list],[first,first+1])
            self.assertFalse(generate.call_args.kwargs["stream"])
            self.assertEqual(generate.call_args.kwargs["language"],"English")
            self.assertNotIn("instruct",generate.call_args.kwargs)
        with self.assertRaises(ValueError):
            renderer.voices({"segments":[{"speaker":"A"},{"speaker":"B"}]})
        self.ref.write_bytes(b"tamper")
        with patch("qwen_a0_renderer.generate") as generate:
            with self.assertRaises(ValueError):
                renderer("A.","clear",24000)
            generate.assert_not_called()


if __name__=="__main__":
    unittest.main()
