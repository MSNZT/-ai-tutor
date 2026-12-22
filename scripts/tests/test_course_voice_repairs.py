"""Voice bridge regressions without starting a microphone, model or API."""
import sys
import types
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import numpy as np
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/"scripts"))
from course_voice_io import VoiceBranchIO
from course.guided_acoustics import PHONES,BLANK,INDEX,MODEL_SHA256
from voice_beta_journal import wav_bytes

def audio():
    return (np.sin(np.arange(16000)*.03)*.04).astype(np.float32)

def pcm16(raw):
    return np.round(np.clip(raw,-1,.9999)*32768).astype("<i2")

def modules(**extra):
    result={name:types.ModuleType(name) for name in
            ("ai_tutor","ai_tutor.audio","ai_tutor.audio.processing",
             "ai_tutor.inference","ai_tutor.inference.pronunciation")}
    result["ai_tutor.audio.processing"].pcm16=pcm16
    for key,value in extra.items():setattr(result["ai_tutor.inference.pronunciation"],key,value)
    return result

class VoiceRepairTests(unittest.TestCase):
    def voice(self,text):
        io=VoiceBranchIO.__new__(VoiceBranchIO)
        io.io=SimpleNamespace(stt=SimpleNamespace(recognize=lambda raw,target:SimpleNamespace(text=text)))
        io.remote_capture=audio
        io.manual_port=None
        io.guided_short=False
        io.guided_spelling=False
        io.guided_active=True
        io.capture_observer=None
        io.measure=lambda stage,op:op()
        io.write=lambda _:None
        io.confirm_always=True
        io.auto_retry_uncertain=False
        io.on_transcript=lambda *_:self.fail("Unexpected transcript")
        io.read=lambda _:self.fail("Unexpected confirmation")
        return io

    def test_empty_or_nonlexical_asr_does_not_open_confirmation(self):
        for text in ("","   ",".","?!","…","🎵"):
            io=self.voice(text)
            with patch.dict(sys.modules,modules()):
                self.assertIsNone(io.capture())
            self.assertEqual(io.capture_status,"unrecognized")

    def test_single_letter_and_digit_are_not_dropped(self):
        for text in ("I","7","Я"):
            io=self.voice(text)
            io.on_transcript=lambda *_:None
            io.read=lambda _:""
            with patch.dict(sys.modules,modules()):
                sample=io.capture()
            self.assertEqual(sample["text"],text)
            self.assertEqual(io.capture_status,"recognized")

    def test_nonempty_manual_edit_remains_available(self):
        io=self.voice("Helo")
        events=[]
        io.on_transcript=lambda text,automatic:events.append((text,automatic))
        io.read=lambda _: "Hello"
        with patch.dict(sys.modules,modules()):
            sample=io.capture()
        self.assertEqual(events,[("Helo",False)])
        self.assertEqual(sample["text"],"Hello")
        self.assertTrue(sample["confirmed"])
        self.assertTrue(sample["transcript_reviewed"])
        self.assertTrue(sample["wav"].startswith(b"RIFF"))

    def test_actual_bridge_passes_float32_and_all_43_logits(self):
        class Session:
            def get_inputs(self):return [SimpleNamespace(name="input_values",type="tensor(float)")]
            def get_outputs(self):return [SimpleNamespace(name="logits")]
            def run(self,outputs,inputs):
                x=inputs["input_values"]
                assert x.dtype==np.float32 and x.shape==(1,16000) and x.flags.c_contiguous
                rows=np.full((1,5,43),-12.,dtype=np.float32)
                for i,phone in enumerate(("[PAD]","B","[PAD]","AY","[PAD]")):
                    rows[0,i,INDEX[phone]]=12.
                return [rows]
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"pinned-fixture.onnx"
            path.touch()
            engine=SimpleNamespace(path=path,failed=False,session=None,session_factory=lambda _:Session())
            engine.release=lambda:setattr(engine,"session",None)
            io=SimpleNamespace(io=SimpleNamespace(pronunciation=engine),measure=lambda stage,op:op())
            sample={"wav":wav_bytes(pcm16(audio()).tobytes()),"confirmed":True,"transcript_reviewed":True,"text":"Bye."}
            fixture=modules(PHONES=PHONES[:41],BLANK=BLANK,SHA256=MODEL_SHA256,
                            normalize_audio=lambda x:x.astype(np.float64))
            with patch.dict(sys.modules,fixture),patch.dict("os.environ",{"AI_TUTOR_PRONUNCIATION":"1","AI_TUTOR_EXPERIMENTAL_PHONETICS":"1"}):
                result=VoiceBranchIO.assess_guided_pronunciation(io,"Bye",sample)
                automatic=VoiceBranchIO.assess_guided_pronunciation(io,"Bye",{**sample,"transcript_reviewed":False})
                self.assertEqual(automatic.status,"match")
                self.assertIsNone(VoiceBranchIO.assess_guided_pronunciation(io,"Bye",
                    {**sample,"transcript_reviewed":False,"stt_mask_recovered":True}))
                self.assertIsNone(VoiceBranchIO.assess_guided_pronunciation(io,"Bye",{**sample,"text":"Hi."}))
            self.assertEqual(result.status,"match")
            self.assertFalse(engine.failed)
            self.assertIsNone(engine.session)

if __name__=="__main__":
    unittest.main()
