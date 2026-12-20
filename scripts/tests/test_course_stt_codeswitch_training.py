"""Модель-независимые проверки контракта исследовательского адаптера."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import course_stt_codeswitch_training as cs


class SwitchTrainingTests(unittest.TestCase):
    def test_metadata_text(self):
        self.assertEqual(cs.clean("Он сказал **hello** и ушёл."), "Он сказал hello и ушёл.")
        self.assertFalse(cs.clean("Hello world"))
        self.assertFalse(cs.clean("Привет мир"))
        self.assertFalse(cs.clean("Привет hi <|im_end|>"))
        self.assertFalse(cs.clean("Привет hi 中文"))
        self.assertEqual(cs.group_id("0012_rus-spk0_sample0"), "12")

    def test_path(self):
        self.assertEqual(cs.audio_path({"file_name": "audio/rus/a.wav"}, "xtts/train"),
                         "xtts/train/audio/rus/a.wav")
        self.assertEqual(cs.audio_path({"audio": {"path": "read/test/audio/a.wav"}}, "read/test"),
                         "read/test/audio/a.wav")
        self.assertIsNone(cs.audio_path({}, "read/test"))
        for path in ("/tmp/a.wav", "../a.wav", "audio/a.py"):
            with self.assertRaises(ValueError):
                cs.audio_path({"file_name": path}, "read/test")

    def test_splits(self):
        rows = [dict(source_id=f"{i}_{j}", group=str(i), text=f"Слово hello {i}",
                     duration=2., speaker=str(j), remote="a.wav")
                for i in range(12) for j in range(2)]
        with patch.dict(cs.MINIMUM, {"train": 2, "dev": 2, "test": 2}):
            groups, texts = {"0"}, set()
            a = cs.select(rows, 5, groups, texts, "dev")
            b = cs.select(rows, 5, groups, texts, "train")
            self.assertEqual(len(a), 5)
            self.assertEqual(len(b), 5)
            self.assertTrue({r["group"] for r in a}.isdisjoint(r["group"] for r in b))
            self.assertNotIn("0", {r["group"] for r in a+b})

    def test_screen(self):
        before = dict(edits=20, en_edits=12, ru_edits=8, exact=10)
        after = dict(edits=15, en_edits=8, ru_edits=7, exact=11)
        m = dict(baseline=before, adapter=after, new_corrections=0, new_noise=0, new_empty=0)
        self.assertTrue(cs.improved(m))
        self.assertFalse(cs.improved({**m, "new_corrections": 1}))
        self.assertFalse(cs.improved({**m, "adapter": {**after, "ru_edits": 9}}))
        self.assertFalse(cs.improved({**m, "adapter": {**after, "en_edits": 12}}))
