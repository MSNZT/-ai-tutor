"""Модель-независимые регрессии инвентаризации gated SwitchLingua."""
import csv
import io
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import course_stt_switchlingua_inventory as inv


def csv_bytes(header, rows):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(header)
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8")


class SwitchLinguaInventoryTests(unittest.TestCase):
    def test_conflicting_turns_do_not_become_speakers_or_training_rows(self):
        raw = csv_bytes(["id", "instances", "speaker_id"], [
            ["13_2", '["Привет Hello!", "Как сказать Hi?"]', "sensitive-private-label"],
            ["0_0", "Скажи Bye", "sensitive-private-label"],
        ])
        entries = [
            {"path": "Russian/13_2.m4a", "size": 100},
            {"path": "Russian/13_2 2.m4a", "size": 110},
            {"path": "Russian/0_0.m4a", "size": 120},
            {"path": "Russian/unknown.wav", "size": None},
        ]
        report, files = inv.inspect(raw, entries, "a" * 40)
        self.assertEqual(report["audio"]["audio_files"], 4)
        self.assertEqual(report["audio"]["ambiguous_context_turn_keys"], 1)
        self.assertEqual(report["audio"]["context_ids"], 2)
        self.assertEqual(report["audio"]["files_without_context_turn"], 1)
        self.assertIsNone(report["audio"]["recorded_speakers"])
        self.assertFalse(report["speaker_split_verified"])
        self.assertFalse(report["ready_to_train"])
        self.assertFalse(report["verbatim_verified"])
        self.assertEqual(report["possible_speaker_columns"], ["speaker_id"])
        self.assertEqual(report["csv"]["columns"][0]["unique_pair_match_rows"], 1)
        self.assertEqual(report["csv"]["columns"][0]["ambiguous_pair_match_rows"], 1)
        self.assertEqual(report["csv"]["columns"][1]["shapes"]["list:str"], 1)
        self.assertEqual(len(files), 4)
        share = json.dumps(report, ensure_ascii=False)
        for private in ("sensitive-private-label", "Привет Hello!", "13_2.m4a", "Скажи Bye"):
            self.assertNotIn(private, share)

    def test_numeric_context_matches_are_hypotheses(self):
        raw = csv_bytes(["index", "text"], [["0", "Скажи Hello"], ["1", "Скажи Bye"]])
        entries = [{"path": "Russian/0_0.m4a", "size": 10},
                   {"path": "Russian/1_0.m4a", "size": 10}]
        report, _ = inv.inspect(raw, entries, "b" * 40)
        self.assertEqual(report["row_index_hypotheses"]["zero_based_context_overlap"], 2)
        self.assertEqual(report["csv"]["columns"][0]["matching_distinct_contexts"], 2)
        self.assertFalse(report["transcript_mapping_verified"])
        self.assertFalse(report["ready_to_train"])

    def test_other_language_and_escape_fail_closed(self):
        for path in ("Spanish/0_0.m4a", "Russian/../Spanish/0_0.m4a", "/Russian/0.m4a"):
            with self.subTest(path=path):
                with self.assertRaises(ValueError):
                    inv.audio_inventory([{"path": path, "size": 100}])

    def test_malformed_csv_is_not_silently_truncated(self):
        for raw in (b"id,id\n1,2\n", b"id,text\n1,2,3\n", b"id,text\n"):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    inv.read_csv(raw)

    def test_explicit_audio_path_is_not_transcript(self):
        raw = csv_bytes(["audio", "text"], [["Russian/1_0.m4a", "Можно сказать Hi?"]])
        report, _ = inv.inspect(raw, [{"path": "Russian/1_0.m4a", "size": 42}], "c" * 40)
        self.assertEqual(report["csv"]["columns"][0]["exact_path_match_rows"], 1)
        self.assertEqual(report["csv"]["columns"][1]["mixed_script_cells"], 1)
        self.assertEqual(report["downloaded_audio_files"], 0)
        self.assertFalse(report["ready_to_train"])

    def test_pandas_index_and_structured_dialogue_are_reported_without_values(self):
        raw = csv_bytes(["", "instances"], [["0", "[{'speaker': 'person-private', 'text': 'Хочу Hello'}]"]])
        report, _ = inv.inspect(raw, [{"path": "Russian/0_0.m4a", "size": 20}], "d" * 40)
        self.assertEqual(report["csv"]["columns"][0]["name"], "(unnamed:0)")
        nested = report["csv"]["columns"][1]
        self.assertEqual(nested["shapes"]["list:dict"], 1)
        self.assertEqual(nested["nested_known_fields"], {"speaker": 1, "text": 1})
        self.assertNotIn("person-private", json.dumps(report))
        self.assertFalse(report["speaker_split_verified"])

    def test_inventory_is_order_independent(self):
        raw = csv_bytes(["text"], [["Скажи Hello"]])
        entries = [{"path": "Russian/0_0.m4a", "size": 20},
                   {"path": "Russian/1_0.m4a", "size": 30}]
        first, _ = inv.inspect(raw, entries, "e" * 40)
        second, _ = inv.inspect(raw, list(reversed(entries)), "e" * 40)
        self.assertEqual(first, second)
