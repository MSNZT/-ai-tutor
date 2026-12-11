import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from short_transcript import short_english_candidate

class Recognizer:
    def __init__(self):
        self.language=None
        self.calls=[]
    def transcribe(self,audio):
        self.calls.append(self.language)
        return SimpleNamespace(text="I",language="en")

class ShortSpeechTests(unittest.TestCase):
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
