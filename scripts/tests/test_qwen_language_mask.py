"""Проверка автомата и слепого отчёта без MLX, аудио и весов."""
from pathlib import Path
import sys
import json
import tempfile
import unittest
from types import SimpleNamespace
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from qwen_language_mask import MaskSpec, MaskSampler, supported_text_piece, install_sampler, resolve_sampler_hook
from course_qwen_mask_audit import score, summarize, distance, selective_rows, recover_summary, write_report, ARMS, SELECTIVE

class Tokenizer:
    pieces={0:"<eos>",1:"language",2:" English",3:" Russian",4:" None",
            5:"<asr_text>",6:"Hi",7:"Привет",8:"你好",9:"\ufffd",10:" French",
            11:" Spanish",12:"!",13:" ",14:"<special>"}
    headers={"English":2,"Russian":3,"None":4,"French":10,"Spanish":11}
    all_special_ids=[0,14]
    def get_added_vocab(self):return {"<asr_text>":5,"<special>":14}
    def get_vocab(self):return {p:i for i,p in self.pieces.items()}
    def encode(self,text,add_special_tokens=False):
        return [1,self.headers[text.split()[1].split("<")[0]],5]
    def decode(self,ids,**_):return "".join(self.pieces[i] for i in ids)
    def batch_decode(self,groups,**kw):return [self.decode(g,**kw) for g in groups]

MX=SimpleNamespace(array=np.array,argmax=np.argmax,where=np.where)
def logits(*ids):
    r=np.full(len(Tokenizer.pieces),-100.)
    for j,k in enumerate(ids):r[k]=10.-j
    return r

class MaskTests(unittest.TestCase):
    def setUp(self):
        self.spec=MaskSpec(Tokenizer(),{0})
    def test_allowed_scripts_and_partial_utf8(self):
        for text in ("Hi!","Привет","café"," 123","I’m","\u0301","€"):
            self.assertTrue(supported_text_piece(text,self.spec.scripts),text)
        for text in ("你好","مرحبا","안녕","\ufffd","hi你好","\x00",""):
            self.assertFalse(supported_text_piece(text,self.spec.scripts),text)
        self.assertIn(0,self.spec.body)
        self.assertIn(6,self.spec.body)
        self.assertIn(7,self.spec.body)
        self.assertFalse({5,8,9,14}.intersection(self.spec.body))

    def test_header_mask_disallows_other_language_not_answers(self):
        s=MaskSampler(MX,self.spec,script_mask=False,cache={})
        self.assertEqual(s(logits(1)),1)
        self.assertEqual(s(logits(10,3,2)),3)
        self.assertEqual(s(logits(5)),5)
        self.assertEqual(s.stage,"body")
        self.assertEqual(s.header_changed,1)
        self.assertEqual(s(logits(8,6)),8)
        self.assertEqual(s(logits(0)),0)

    def test_masked_mixed_text_can_switch_scripts_without_reload(self):
        s=MaskSampler(MX,self.spec,script_mask=True,cache={})
        for x in (1,2,5):
            self.assertEqual(s(logits(x)),x)
        self.assertEqual(s(logits(8,6)),6)
        self.assertEqual(s(logits(14,9,7)),7)
        self.assertEqual(s(logits(12)),12)
        self.assertEqual(s(logits(0,6)),0)

    def test_eos_and_none_are_not_forced_to_speech(self):
        for sequence in ((0,), (1,4,5)):
            s=MaskSampler(MX,self.spec,script_mask=True,cache={})
            for x in sequence:self.assertEqual(s(logits(x)),x)
            self.assertEqual(s.stage,"end")
            self.assertEqual(s(logits(6,7,0)),0)

    def test_single_language_profile_disallows_other_header_and_script(self):
        spec=MaskSpec(Tokenizer(),{0},("English",))
        self.assertNotIn(7,spec.body)
        self.assertIn(6,spec.body)
        sampler=MaskSampler(MX,spec,script_mask=True,cache={})
        for token in (1,):sampler(logits(token))
        self.assertEqual(sampler(logits(3,10,2)),2)
        sampler(logits(5))
        self.assertEqual(sampler(logits(7,6)),6)
        silent=MaskSampler(MX,spec,script_mask=True,cache={})
        silent(logits(1));self.assertEqual(silent(logits(4,2)),4)
        silent(logits(5));self.assertEqual(silent(logits(6,0)),0)

    def test_profile_extension_reuses_latin(self):
        extended=MaskSpec(Tokenizer(),{0},("English","Spanish"))
        self.assertEqual(extended.scripts,{"LATIN"})
        self.assertNotIn(7,extended.body)
        self.assertIn(6,extended.body)
        with self.assertRaises(ValueError):MaskSpec(Tokenizer(),{0},("English","Chinese"))

    def test_hook_used_and_restored_even_on_error(self):
        class Model:
            def stream_generate(self, audio, *, sampler=None):
                return [int(sampler(logits(x))) for x in (1,2,5,8)]
        model=Model()
        original=Model.stream_generate
        with install_sampler(model,MX,self.spec,"header-script",{}) as samplers:
            self.assertEqual(model.stream_generate(None)[-1],0) # EOS ties for first valid token
        self.assertEqual(len(samplers),1)
        self.assertIs(Model.stream_generate,original)
        with self.assertRaises(RuntimeError):
            with install_sampler(model,MX,self.spec,"header",{}):pass
        self.assertIs(Model.stream_generate,original)
        with self.assertRaisesRegex(RuntimeError,"decode"):
            with install_sampler(model,MX,self.spec,"header",{}):raise RuntimeError("decode")
        self.assertIs(Model.stream_generate,original)

    def test_mlx_wrapper_delegate_generate_to_inner_instance(self):
        # Воспроизводим именно Model из MLX Audio: у класса-обёртки
        # метода нет, а связанный метод принадлежит внутренней модели.
        class Qwen3ASRModel:
            def stream_generate(self, audio, *, sampler=None):
                choose = sampler or (lambda x: np.argmax(x, axis=-1))
                return [int(choose(logits(*choices)))
                        for choices in ((1,), (2,), (5,), (8,6), (0,))]
            def generate(self, audio):
                return self.stream_generate(audio, sampler=None)
        class Model:
            def __init__(self): self._model=Qwen3ASRModel()
            def __getattr__(self,name): return getattr(self._model,name)
        model, other = Model(), Model()
        original=Qwen3ASRModel.stream_generate
        self.assertFalse(hasattr(Model,"stream_generate"))
        self.assertIs(resolve_sampler_hook(model)[0],model._model)
        self.assertEqual(model.generate(None),[1,2,5,8,0])
        with install_sampler(model,MX,self.spec,"header-script",{}) as samplers:
            self.assertEqual(model.generate(None),[1,2,5,6,0])
            self.assertEqual(other.generate(None),[1,2,5,8,0])
        self.assertEqual(len(samplers),1)
        self.assertIs(Qwen3ASRModel.stream_generate,original)
        self.assertEqual(model.generate(None),[1,2,5,8,0])
        self.assertFalse(hasattr(Model,"stream_generate"))

    def test_inherited_hook_restores_class_namespace(self):
        class Base:
            def stream_generate(self, audio, *, sampler=None):
                return [int(sampler(logits(x))) for x in (1,2,5,0)]
        class Child(Base):pass
        child=Child()
        with install_sampler(child,MX,self.spec,"header",{}):
            self.assertEqual(child.stream_generate(None),[1,2,5,0])
        self.assertNotIn("stream_generate",Child.__dict__)

    def test_hook_rejects_sampler_not_invoked(self):
        class Model:
            def stream_generate(self,audio,*,sampler=None):return []
        model=Model()
        with self.assertRaises(RuntimeError):
            with install_sampler(model,MX,self.spec,"header",{}):model.stream_generate(None)

class AuditTests(unittest.TestCase):
    def row(self,text,arm="neutral"):
        return dict(id="x",text=text,arm=arm,ms=120,cold=False,flat=False,header_changes=0)
    def test_negative_noise_mixed_and_foreign(self):
        ref=dict(reference="bye",target="hi",slice="short_isolated_en",scoring="verbatim")
        self.assertEqual(score(ref,self.row("hi"))["target_neg_false_accept"],1)
        self.assertEqual(score(ref,self.row("你好"))["foreign"],1)
        self.assertEqual(score(ref,self.row("你好"))["word_edits"],1)
        self.assertEqual(score(ref,self.row("bye"))["target_neg_false_accept"],0)
        ref=dict(reference="",slice="noise_control",scoring="noise")
        self.assertEqual(score(ref,self.row("你好"))["noise_hallucination"],1)
        self.assertEqual(score(ref,self.row(""))["noise_hallucination"],0)
        ref=dict(reference="что значит Hi",slice="mixed_read_nc",scoring="verbatim")
        self.assertEqual(score(ref,self.row("что значит Hi"))["both_scripts"],1)
        self.assertEqual(score(ref,self.row("what does hi mean"))["both_scripts"],0)
    def test_selective_fallback_only_for_unsupported_script(self):
        for text, expected, latency in (("嗨","Hi",240), ("bye","bye",120), ("","",120)):
            rows=[self.row(text),self.row("Hi","header"),self.row("Hi","header-script")]
            derived=selective_rows(rows)
            self.assertEqual(len(derived),2)
            for rec in derived:
                self.assertEqual(rec["text"],expected)
                self.assertEqual(rec["ms"],latency)
                self.assertEqual(rec["retried"],int(text=="嗨"))

    def test_numpy_bool_becomes_serializable(self):
        ref=dict(reference="hi",slice="short_isolated_en",scoring="verbatim")
        row=self.row("hi")
        row["flat"]=np.bool_(False)
        result=score(ref,row)
        self.assertIs(type(result["flat"]),bool)
        json.dumps(result,allow_nan=False)

    def test_recover_aggregates_after_numpy_bool_write_failure(self):
        arms=(*ARMS,*SELECTIVE)
        aggregate={"n":145,"exact":100}
        report={"meta":{"model_loads":1},
                "metrics":{"all":{a:aggregate for a in arms}},
                "paired":{a:{"exact_gains":1} for a in arms[1:]},
                "product_default":"neutral",
                "per_record":[{"flat":np.bool_(False)}]}
        with tempfile.TemporaryDirectory() as d:
            old=Path(d)/"old.json";new=Path(d)/"new.json"
            with old.open("w",encoding="utf-8") as file:
                with self.assertRaises(TypeError):
                    json.dump(report,file,ensure_ascii=False,indent=2,allow_nan=False)
            recovered=recover_summary(old)
            self.assertEqual(recovered["metrics"],report["metrics"])
            self.assertEqual(recovered["paired"],report["paired"])
            self.assertFalse(recovered["recovery"]["per_record_complete"])
            self.assertNotIn("per_record",recovered)
            write_report(new,recovered)
            self.assertEqual(json.loads(new.read_text()),recovered)
            old.write_text('{"meta":')
            with self.assertRaises(ValueError):recover_summary(old)

    def test_report_write_is_all_or_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            dest=Path(d)/"report.json"
            with self.assertRaises(TypeError):
                write_report(dest,{"flat":np.bool_(False)})
            self.assertFalse(dest.exists())
            write_report(dest,{"ok":True})
            with self.assertRaises(FileExistsError):write_report(dest,{"ok":False})
            self.assertEqual(json.loads(dest.read_text()),{"ok":True})
            self.assertEqual(list(Path(d).iterdir()),[dest])

    def test_metrics_and_latency(self):
        ref=dict(reference="hello world",slice="long_en",scoring="verbatim")
        m=summarize([score(ref,self.row("hello"))])
        self.assertEqual(m["wer_pct"],50.)
        self.assertEqual(m["p95_ms"],120)
        self.assertEqual(distance(["a","b"],[]),2)

if __name__=="__main__":unittest.main()
