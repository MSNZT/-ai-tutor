"""Voice bridge regressions without starting a microphone, model or API."""
import sys
import types
from pathlib import Path
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import numpy as np
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/"scripts"))
from course_voice_io import VoiceBranchIO

def audio():
    return (np.sin(np.arange(16000)*.03)*.04).astype(np.float32)

def pcm16(raw):
    return np.round(np.clip(raw,-1,.9999)*32768).astype("<i2")

def modules():
    result={name:types.ModuleType(name) for name in
            ("ai_tutor","ai_tutor.audio","ai_tutor.audio.processing",
             "ai_tutor.inference")}
    result["ai_tutor.audio.processing"].pcm16=pcm16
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

    def test_diagnostic_capture_cannot_edit_or_use_guided_help(self):
        io=self.voice("Helo")
        io.guided_active=False
        with patch.dict(sys.modules,modules()):
            sample=io.capture(diagnostic=True)
        self.assertEqual(sample["text"],"Helo")
        self.assertFalse(sample["confirmed"])
        self.assertTrue(sample["wav"].startswith(b"RIFF"))
        self.assertNotIn("transcript_reviewed",sample)

if __name__=="__main__":
    unittest.main()
