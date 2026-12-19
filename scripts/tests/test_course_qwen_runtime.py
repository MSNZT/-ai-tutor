"""Offline bridge tests using a real subprocess with fake model output."""
import base64
from dataclasses import dataclass
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace
import numpy as np
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/"scripts"),str(ROOT)]
from course_qwen_runtime import QwenSTT, STTBackendError, WhisperAuto, REVISION, VERSIONS, worker_main
from course_voice_io import VoiceBranchIO

FAKE = '''
import base64,json,os,sys
print(json.dumps({"event":"ready","revision":%r,"versions":%r}),flush=True)
for line in sys.stdin:
    r=json.loads(line)
    assert set(r)=={"id","pcm"}
    assert "DEEPSEEK_API_KEY" not in os.environ
    audio=base64.b64decode(r["pcm"],validate=True)
    assert len(audio)==32000
    print(json.dumps({"event":"result","id":r["id"],"text":"Can you repeat, только медленнее?"}),flush=True)
''' % (REVISION,VERSIONS)

class WorkerPolicyTests(unittest.TestCase):
    def test_long_neutral_single_pass_and_reject_context(self):
        # Exercise the actual worker loop, with only the MLX model mocked.
        # A long transcript must not be restricted to the old 128-token cap.
        pcm=np.tile(np.array([100,-200],dtype="<i2"),16000*15)
        payload=base64.b64encode(pcm.tobytes()).decode("ascii")
        requests=[{"id":1,"pcm":payload},
                  {"id":2,"pcm":payload,"system_prompt":"expected answer"}]
        stdin=SimpleNamespace(buffer=io.BytesIO(
            b"".join(json.dumps(r).encode()+b"\n" for r in requests)))
        stdout=io.StringIO()
        transcript=" ".join(["word"]*200)+" русский"
        generate=Mock(return_value=SimpleNamespace(text=transcript,language="russian"))
        loader=Mock(return_value=SimpleNamespace(generate=generate))
        seed=Mock()
        mx=SimpleNamespace(random=SimpleNamespace(seed=seed))
        fake_modules={
            "mlx":SimpleNamespace(core=mx),"mlx.core":mx,
            "mlx_audio":SimpleNamespace(),
            "mlx_audio.stt":SimpleNamespace(load=loader),
            "mlx_audio.stt.utils":SimpleNamespace(load_model=loader),
            "huggingface_hub":SimpleNamespace(snapshot_download=Mock(return_value="/cache/"+REVISION)),
        }
        with patch.dict(sys.modules,fake_modules), \
             patch("importlib.metadata.version",side_effect=VERSIONS.__getitem__), \
             patch("sys.stdin",stdin), patch("sys.stdout",stdout):
            self.assertEqual(worker_main(),0)
        loader.assert_called_once_with("/cache/"+REVISION)
        generate.assert_called_once()
        args,kwargs=generate.call_args
        self.assertEqual(kwargs,dict(language=None,temperature=0.,top_p=1.,
                                     top_k=0,max_tokens=2048,verbose=False))
        seed.assert_called_once_with(42)
        expected=np.pad(pcm.astype(np.float32)/32768.,(1600,1600))
        np.testing.assert_array_equal(args[0],expected)
        self.assertEqual(args[0].dtype,np.float32)
        ready,result,error=map(json.loads,stdout.getvalue().splitlines())
        self.assertEqual(ready["event"],"ready")
        self.assertEqual(result,{"event":"result","id":1,"text":transcript,
                                 "language":"russian"})
        self.assertEqual(error,{"event":"error","id":2,"error":"ValueError"})

    def test_selective_mask_preserves_neutral_and_retries_foreign_script(self):
        from contextlib import nullcontext
        payload=base64.b64encode(np.array([1,-1]*8000,dtype="<i2").tobytes()).decode()
        requests=[{"id":i,"pcm":payload} for i in range(1,5)]
        stdin=SimpleNamespace(buffer=io.BytesIO(
            b"".join(json.dumps(r).encode()+b"\n" for r in requests)))
        stdout=io.StringIO()
        generate=Mock(side_effect=[SimpleNamespace(text=t,language=lang) for t,lang in
            [("Hello","English"),("","None"),("嗨","Chinese"),("Hi","English"),("Привет","Russian")]])
        loader=Mock(return_value=SimpleNamespace(generate=generate,_tokenizer=object(),
                                                 _eos_token_ids=lambda:[1]))
        mx=SimpleNamespace(random=SimpleNamespace(seed=Mock()))
        masks=Mock(return_value=nullcontext())
        fake_modules={"mlx":SimpleNamespace(core=mx),"mlx.core":mx,
                      "mlx_audio":SimpleNamespace(),"mlx_audio.stt":SimpleNamespace(),
                      "mlx_audio.stt.utils":SimpleNamespace(load_model=loader),
                      "huggingface_hub":SimpleNamespace(snapshot_download=Mock(return_value="/cache/"+REVISION)),
                      "qwen_language_mask":SimpleNamespace(MaskSpec=Mock(return_value=object()),install_sampler=masks)}
        with patch.dict(sys.modules,fake_modules), patch.dict(os.environ,{"AI_TUTOR_QWEN_MASK":"1"}), \
                patch("importlib.metadata.version",side_effect=VERSIONS.__getitem__), \
                patch("sys.stdin",stdin),patch("sys.stdout",stdout):
            self.assertEqual(worker_main(),0)
        rows=[json.loads(line) for line in stdout.getvalue().splitlines()][1:]
        self.assertEqual([r["text"] for r in rows],["Hello","","Hi","Привет"])
        self.assertEqual(rows[2]["mask_retry"],"recovered")
        self.assertTrue(all("mask_retry" not in row for row in (rows[0],rows[1],rows[3])))
        self.assertEqual(generate.call_count,5)
        masks.assert_called_once()
        loader.assert_called_once()
        self.assertTrue(all(call.kwargs["language"] is None for call in generate.call_args_list))

    def test_profiles_foreign_latin_cross_script_and_manual_en(self):
        from contextlib import nullcontext
        payload=base64.b64encode(np.array([1,-1]*8000,dtype="<i2").tobytes()).decode()
        requests=[{"id":i,"pcm":payload,**({"language_mode":"en"} if i in (5,6) else {})}
                  for i in range(1,8)]
        stdin=SimpleNamespace(buffer=io.BytesIO(b"".join(json.dumps(r).encode()+b"\n" for r in requests)))
        stdout=io.StringIO()
        generate=Mock(side_effect=[SimpleNamespace(text=t,language=lang) for t,lang in [
            ("Hola","Spanish"),("Am I Sam?","English"),
            ("ам ай","English"),("Am I","English"),
            ("Can you repeat, только медленнее?","Russian"),
            ("да","Russian"),
            ("Am I Sam?","English"),("ам","Russian"),
            ("","None")]])
        loader=Mock(return_value=SimpleNamespace(generate=generate,_tokenizer=object(),_eos_token_ids=lambda:[1]))
        mx=SimpleNamespace(random=SimpleNamespace(seed=Mock()))
        masks=Mock(return_value=nullcontext())
        specs=Mock(side_effect=[object(),object()])
        fake_modules={"mlx":SimpleNamespace(core=mx),"mlx.core":mx,
                      "mlx_audio":SimpleNamespace(),"mlx_audio.stt":SimpleNamespace(),
                      "mlx_audio.stt.utils":SimpleNamespace(load_model=loader),
                      "huggingface_hub":SimpleNamespace(snapshot_download=Mock(return_value="/cache/"+REVISION)),
                      "qwen_language_mask":SimpleNamespace(MaskSpec=specs,install_sampler=masks)}
        with patch.dict(sys.modules,fake_modules),patch.dict(os.environ,{"AI_TUTOR_QWEN_MASK":"1"}), \
                patch("importlib.metadata.version",side_effect=VERSIONS.__getitem__), \
                patch("sys.stdin",stdin),patch("sys.stdout",stdout):
            self.assertEqual(worker_main(),0)
        rows=[json.loads(line) for line in stdout.getvalue().splitlines()][1:]
        self.assertEqual([r["text"] for r in rows],["Am I Sam?","Am I","Can you repeat, только медленнее?","да","Am I Sam?","",""])
        self.assertEqual([c.args[2] for c in specs.call_args_list],[("English","Russian"),("English",)])
        self.assertEqual(masks.call_count,4)
        self.assertEqual(generate.call_count,9)
        self.assertEqual(rows[1]["decode_profile"],"en")
        self.assertEqual(rows[5]["mask_retry"],"rejected")
        loader.assert_called_once()

    def test_selecting_qwen_does_not_initialize_eager_parakeet(self):
        @dataclass(frozen=True)
        class Config:
            stt_backend:str="parakeet"
        config=Config()
        def existing_io(tutor,config):
            # The pinned voice checkout constructs Whisper lazily, whereas
            # constructing Parakeet loads its weights immediately.
            self.assertEqual(config.stt_backend,"whisper")
            return SimpleNamespace(stt=object(),set_speed=Mock())
        fake_modules={
            "ai_tutor.tutor.voice_learning":SimpleNamespace(LocalVoiceIO=existing_io),
            "ai_tutor.audio.interruption":SimpleNamespace(check=lambda:None),
        }
        with patch.dict(sys.modules,fake_modules), \
             patch.dict(os.environ,{"AI_TUTOR_STT_BACKEND":"qwen"}):
            voice=VoiceBranchIO(config)
        self.assertEqual(config.stt_backend,"parakeet")
        self.assertIsInstance(voice.io.stt,QwenSTT)
        self.assertIsNone(voice.io.stt.proc)

class QwenBridgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.worker=Path(self.tmp.name)/"worker.py"
        self.worker.write_text(FAKE)
        self.client=QwenSTT(python=sys.executable,worker=self.worker,timeout=2,startup_timeout=3)
        self.audio=np.sin(np.arange(16000)*.01).astype(np.float32)*.1
    def tearDown(self):
        self.client.close()
        self.tmp.cleanup()
    def test_persistent_mixed_and_no_answer_key(self):
        with patch.dict(os.environ,{"DEEPSEEK_API_KEY":"fake-test-secret"}):
            first=self.client.recognize(self.audio,"en")
            pid=self.client.proc.pid
            second=self.client.recognize(self.audio,"en")
        self.assertEqual(first.text,"Can you repeat, только медленнее?")
        self.assertEqual(first.language,"mixed")
        self.assertFalse(first.auto_acceptable)
        self.assertEqual(first.text,second.text)
        self.assertEqual(self.client.proc.pid,pid)
    def test_unsupported_output_never_exposes_script_or_restarts_worker(self):
        self.worker.write_text(FAKE.replace("Can you repeat, только медленнее?","嗨"))
        self.assertIsNone(self.client.recognize(self.audio,"en"))
        self.assertEqual(self.client.last_decode_status,"unsupported_script")
        pid=self.client.proc.pid
        self.assertIsNone(self.client.recognize(self.audio,"en"))
        self.assertEqual(self.client.proc.pid,pid)

    def test_supported_script_does_not_confuse_mixed_speech_with_error(self):
        from course_qwen_runtime import supported_course_script
        for text in ("Hi!","Привет!","Can you repeat, только медленнее?","café","123"):
            self.assertTrue(supported_course_script(text))
        for text in ("嗨","Hi 你好","こんにちは","안녕","مرحبا"):
            self.assertFalse(supported_course_script(text))

    def test_language_hint_independent_of_target_and_explicit_foreign_label(self):
        from course_qwen_runtime import language_hint
        for target in ("en", "ru", "es", None):
            self.assertEqual(language_hint("Hi",None,target),("en","script_profile_hint"))
            self.assertEqual(language_hint("Salut","French",target),("und","outside_profile"))
            self.assertEqual(language_hint("Hola","Spanish",target),("und","outside_profile"))
            self.assertEqual(language_hint("Привет","Ukrainian",target),("und","outside_profile"))
            self.assertEqual(language_hint("Что значит Hi","Chinese",target),("mixed","script"))
        self.assertEqual(language_hint("café","English"),("en","model"))
        self.assertEqual(language_hint("привет",None),("ru","script"))

    def test_foreign_label_is_not_submitted_as_english(self):
        self.worker.write_text(FAKE.replace("Can you repeat, только медленнее?", "Hola").replace(
            '"text":"Hola"', '"text":"Hola","language":"Spanish"'))
        self.assertIsNone(self.client.recognize(self.audio,"en"))
        self.assertEqual(self.client.last_decode_status,"unsupported_script")

    def test_explicit_mode_on_wire_has_no_answer_or_task(self):
        self.worker.write_text(FAKE.replace('assert set(r)=={"id","pcm"}',
            'assert set(r)=={"id","pcm","language_mode"} and r["language_mode"]=="en"').replace(
            'Can you repeat, только медленнее?', 'Am I Sam?'))
        result=self.client.recognize(self.audio,"en",language_mode="en")
        self.assertEqual(result.text,"Am I Sam?")
        self.assertEqual(result.diagnostics["language_mode"],"en")
        self.assertFalse(result.auto_acceptable)

    def test_flat_input_never_starts_worker(self):
        self.assertIsNone(self.client.recognize(np.zeros(16000),"en"))
        self.assertIsNone(self.client.proc)
    def test_invalid_signal(self):
        with self.assertRaises(STTBackendError):
            self.client.recognize(np.array([0.,float("nan")]),"en")
    def test_bad_reply_terminates_worker(self):
        self.worker.write_text(FAKE.replace('"id":r["id"]','"id":r["id"]+1'))
        with self.assertRaises(STTBackendError):
            self.client.recognize(self.audio,"en")
        self.assertIsNone(self.client.proc)
    def test_timeout_terminates_worker(self):
        self.worker.write_text(FAKE.replace('    print(json.dumps({"event":"result"', '    import time; time.sleep(10)\n    print(json.dumps({"event":"result"'))
        self.client.timeout=.1
        with self.assertRaises(STTBackendError):
            self.client.recognize(self.audio,"en")
        self.assertIsNone(self.client.proc)
    def test_pronunciation_off_without_model_access(self):
        with patch.dict(os.environ,{"AI_TUTOR_EXPERIMENTAL_PHONETICS":"0"}):
            self.assertIsNone(VoiceBranchIO.assess_guided_pronunciation(object(),"bye",{}))
    def test_whisper_auto_preserves_mixed(self):
        class Fake:
            language="en"
            def transcribe(self,audio):
                assert self.language is None
                return SimpleNamespace(text="I work, почему?",language="ru",
                                       audio_duration=1.,processing_time=.2)
        fake=Fake()
        result=WhisperAuto(fake).recognize(self.audio,"en")
        self.assertEqual(result.text,"I work, почему?")
        self.assertEqual(result.language,"mixed")
        self.assertFalse(result.auto_acceptable)
        self.assertEqual(fake.language,"en")
if __name__=="__main__":
    unittest.main()
