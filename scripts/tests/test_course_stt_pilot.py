"""Проверки отбора примеров без MLX и скачивания данных."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from course_stt_pilot import balanced, clean_ru


class PilotTests(unittest.TestCase):
    def test_ru(self):
        self.assertEqual(clean_ru(" Как  дела? "), "Как дела?")
        for text in ("", "Hello", "Как сказать Hi?", "<|im_end|>", "[шум]", "123"):
            self.assertFalse(clean_ru(text))

    def test_paired(self):
        en, ru = [[dict(language=lang, sha256=f"{lang}{i}") for i in range(n)]
                  for lang, n in (("en", 17), ("ru", 20))]
        rows = balanced(en, ru)
        self.assertEqual(rows, balanced(en, ru))
        self.assertEqual(len(rows), 34)
        for i in range(0, len(rows), 2):
            self.assertNotEqual(rows[i]["language"], rows[i+1]["language"])
        with self.assertRaises(ValueError):
            balanced(en, en)
        with self.assertRaises(ValueError):
            balanced(en, ru[:5])
