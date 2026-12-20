"""Контракт Groq replay без сети, API-ключа и MLX."""
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import course_stt_groq_synthetic as groq


class SyntheticGroqTests(unittest.TestCase):
    def test_exact_panel(self):
        self.assertEqual(len(groq.TEXTS),36)
        self.assertEqual([sum(groq.group(i)==g for i in range(1,37)) for g in ("en","ru","mixed")],[12,5,19])
        self.assertEqual(groq.TEXTS[14],"Как переводится Am I right?")

    def test_requests(self):
        neutral=groq.request_kwargs(b"wav","large-v3","neutral")
        self.assertNotIn("prompt",neutral)
        self.assertNotIn("language",neutral)
        self.assertEqual(neutral["file"],("speech.wav",b"wav"))
        mixed=groq.request_kwargs(b"wav","turbo","mixed-prompt")
        self.assertEqual(mixed["prompt"],groq.PROMPTS["mixed-prompt"])
        self.assertEqual(mixed["model"],"whisper-large-v3-turbo")

    def test_metrics_and_bad_grammar(self):
        class Fake:
            def create(self,**kwargs):
                return SimpleNamespace(text="She doesn't like it.")
        client=SimpleNamespace(audio=SimpleNamespace(transcriptions=Fake()))
        row=groq.request(client,b"wav","large-v3","neutral")
        score=groq.score(groq.TEXTS[30],groq.CORRECTED[31],row)
        summary=groq.metrics([dict(id=31,group="en",score=score,wall_ms=row["wall_ms"])])
        self.assertEqual(summary["all"]["exact"],0)
        self.assertEqual(summary["intentional_wrong"]["corrections"],1)
