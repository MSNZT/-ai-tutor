"""Проверки метаданных Tatoeba без сети и модели."""
import bz2
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from course_stt_data_inventory import allowed_license, classify, inventory


class InventoryTests(unittest.TestCase):
    def test_strict_audio_license(self):
        for value in ("CC-BY 2.0 FR", "CC BY 4.0", "CC0-1.0",
                      "https://creativecommons.org/licenses/by/4.0/"):
            self.assertTrue(allowed_license(value))
        for value in ("", "CC BY", "CC BY-NC 4.0", "CC BY-SA 4.0", "proprietary"):
            self.assertFalse(allowed_license(value))

    def test_short_and_mixed_candidates(self):
        self.assertEqual(classify("Hi!", "eng"), ("eng_one_word", "hi"))
        self.assertEqual(classify("Что это?", "rus"), ("rus_2_4_words", "что это"))
        self.assertEqual(classify("Что значит am?", "rus")[0], "mixed_script_candidate")
        for value in ("[Hi]", "Hello 世界", "Привет", "1 2", "one two three four five six seven eight nine"):
            self.assertIsNone(classify(value, "eng"))

    def test_manifest_and_share(self):
        with tempfile.TemporaryDirectory() as root:
            out = Path(root)
            paths = {k: out / k for k in ("audio", "eng", "rus")}
            payload = ("1\t11\treader-a\tCC BY 4.0\t\n"
                       "1\t12\treader-a\tCC BY 4.0\t\n"
                       "2\t21\treader-b\tCC BY-NC 4.0\t\n"
                       "3\t31\treader-b\tCC0 1.0\t\n").encode()
            with tarfile.open(paths["audio"], "w:bz2") as archive:
                item = tarfile.TarInfo("sentences_with_audio.csv")
                item.size = len(payload)
                archive.addfile(item, io.BytesIO(payload))
            with bz2.open(paths["eng"], "wt", encoding="utf-8") as f:
                f.write("1\teng\tHi!\twriter-a\t2020\t2020\n")
                f.write("2\teng\tBye!\twriter-a\t2020\t2020\n")
            with bz2.open(paths["rus"], "wt", encoding="utf-8") as f:
                f.write("3\trus\tПривет!\twriter-b\t2020\t2020\n")
            share = inventory(paths, out)
            self.assertEqual(share["bins"]["eng_one_word"]["candidates"], 1)
            self.assertEqual(share["bins"]["rus_one_word"]["contributor_groups"], 1)
            self.assertNotIn("reader-", json.dumps(share))
            rows = [json.loads(line) for line in (out / "candidates.LOCAL.jsonl").read_text().splitlines()]
            self.assertEqual({r["audio_id"] for r in rows}, {"11", "31"})
            self.assertEqual({r["status"] for r in rows}, {"metadata_candidate"})
