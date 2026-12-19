import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from short_transcript import has_pcm_variation,short_english_candidate,transcript_policy

class Recognizer:
    def __init__(self):
        self.language=None
        self.calls=[]
    def transcribe(self,audio):
        self.calls.append(self.language)
        return SimpleNamespace(text="I",language="en")

class ShortSpeechTests(unittest.TestCase):
    def test_flat_input_has_no_recognition_path_and_quiet_variation_is_preserved(self):
        for pcm in ([],[0]*16000,[13]*32000):
            self.assertFalse(has_pcm_variation(pcm))
        self.assertTrue(has_pcm_variation([0,0,1,0]))

    def test_short_language_fallback_does_not_inject_expected_word(self):
        r=Recognizer()
        result=short_english_candidate(r,[0]*3200,SimpleNamespace(text="ай",language="ru"),lambda _,op:op())
        self.assertEqual(result.text,"I")
        self.assertEqual(r.calls,["en"])
        self.assertIsNone(r.language)
        original=SimpleNamespace(text="Bye",language="en")
        self.assertIs(short_english_candidate(r,[0]*3200,original,lambda _,op:op()),original)
        self.assertEqual(r.calls,["en"])
    def test_preserve_russian_question(self):
        r=Recognizer()
        for text in ("А что мне сделать нужно?", "Почему?","повтори"):
            original=SimpleNamespace(text=text,language="ru")
            self.assertIs(short_english_candidate(r,[0]*3200,original,lambda _,op:op()),original)
        self.assertEqual(r.calls,[])

    def test_short_guided_candidate_is_provisional_not_forced_confirmation(self):
        r=SimpleNamespace(text="Hello",language="en",auto_acceptable=False)
        self.assertTrue(transcript_policy(r,guided_active=True,guided_short=True))
        self.assertFalse(transcript_policy(r,guided_active=True,guided_short=True,confirm_always=True))
        self.assertFalse(transcript_policy(r,guided_active=True,guided_short=False))
        self.assertFalse(transcript_policy(r,guided_active=False,guided_short=True))
        self.assertFalse(transcript_policy(SimpleNamespace(text="ай",language="ru",auto_acceptable=False),guided_active=True,guided_short=True))
        self.assertFalse(transcript_policy(SimpleNamespace(text="",language="en",auto_acceptable=True),guided_active=True,guided_short=True))
        self.assertTrue(transcript_policy(SimpleNamespace(text="Hello",language="en",auto_acceptable=True),guided_active=True,guided_short=True))
