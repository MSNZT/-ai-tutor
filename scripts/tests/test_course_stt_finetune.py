"""Модель-независимые регрессии изолированного smoke; запуск на Mac."""
import io
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from course_stt_finetune import answer_tokens, index_tables, usable_en


class FinetuneContractTests(unittest.TestCase):
    def tables(self, tables):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "fixture.tar.gz"
            with tarfile.open(path, "w:gz") as tf:
                for name, content in tables.items():
                    raw = content.encode()
                    info = tarfile.TarInfo(name)
                    info.size = len(raw)
                    tf.addfile(info, io.BytesIO(raw))
            with tarfile.open(path, "r:gz") as tf:
                return index_tables(tf, tf.getmembers())

    def test_only_explicit_split(self):
        rows, counts = self.tables({
            "all.tsv": "audio_file\ttranscription\tclient_id\tsplit\tduration_ms\n"
                       "a.mp3\tHi\ta\ttrain\t1000\n"
                       "b.mp3\tHi\tb\ttest\t1000\n"
                       "c.mp3\tHi\tc\t\t1000\n",
            "dev.tsv": "audio_file\ttranscription\tclient_id\tduration_ms\n"
                       "d.mp3\tHello\td\t1000\n",
        })
        self.assertEqual(counts, {"train": 1, "test": 1, "dev": 1})
        self.assertNotIn("c.mp3", rows)
        self.assertEqual(rows["b.mp3"]["split"], "test")

    def test_conflicting_split_fails(self):
        with self.assertRaises(ValueError):
            self.tables({"train.tsv": "audio_file\ttranscription\tclient_id\tsplit\n"
                                      "a.mp3\tHi\ta\ttest\n"})

    def test_conflicting_duplicate_fails(self):
        head = "audio_file\ttranscription\tclient_id\n"
        with self.assertRaises(ValueError):
            self.tables({"train.tsv": head + "a.mp3\tHi\ta\n",
                         "test.tsv": head + "a.mp3\tHi\ta\n"})

    def test_target_first_token_supervised_and_eos(self):
        inputs, offset, labels = answer_tokens([3, 5, 6], [7, 8, 9])
        self.assertEqual(inputs, [3, 5, 6, 7, 8])
        self.assertEqual(offset, 2)
        self.assertEqual(labels, [7, 8, 9])
        self.assertEqual(len(inputs) - offset, len(labels))

    def test_do_not_correct_learner_or_admit_annotation(self):
        self.assertTrue(usable_en("Am I Sam?"))
        self.assertTrue(usable_en("I'm um, Sam."))
        self.assertFalse(usable_en("[silence]"))
        self.assertFalse(usable_en("Hi [noise]"))
        self.assertFalse(usable_en("Привет"))
        self.assertFalse(usable_en("<|im_end|>"))
