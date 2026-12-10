import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lexical_candidates import build_candidates

HEADER = "word\ttag\tlevel_freq@a1\tlevel_freq@a2\tlevel_freq@b1\tlevel_freq@b2\tlevel_freq@c1\ttotal_freq@total\n"

class CandidateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "fixture.tsv"

    def test_candidate_ranking_and_provenance(self):
        self.path.write_text(HEADER + "address\tN\t1\t2\t8\t20\t4\t35\naddress\tV\t0\t1\t2\t30\t10\t43\nhello\tINTJ\t20\t10\t0\t0\t0\t30\n", encoding="utf-8")
        result = build_candidates(self.path, ROOT, "B2", 10)
        self.assertEqual(result["license"], "CC-BY-NC-SA-4.0")
        self.assertEqual(result["eligible_rows"], 2)
        self.assertEqual([r["source_pos"] for r in result["candidate_rows"]], ["V", "N"])
        for row in result["candidate_rows"]:
            self.assertEqual(set(row["exact_form_candidate_sense_ids"]), {
                "sense.en.a0.lexis.02.o02.009",
                "sense.en.b2.lexis.02.o02.001",
                "sense.en.b2.lexis.02.o02.002",
            })
            self.assertEqual(row["status"], "needs_sense_theme_level_review")
        self.assertEqual(len(result["input_sha256"]), 64)

    def test_duplicate_rejected(self):
        row = "hello\tINTJ\t1\t2\t3\t4\t5\t15\n"
        self.path.write_text(HEADER + row + row, encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            build_candidates(self.path, ROOT, "A1")

    def test_invalid_frequency_rejected(self):
        self.path.write_text(HEADER + "hello\tINTJ\tnan\t2\t3\t4\t5\t15\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Invalid frequency"):
            build_candidates(self.path, ROOT, "A1")

    def test_missing_header_rejected(self):
        self.path.write_text("word\ttag\nhello\tINTJ\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            build_candidates(self.path, ROOT, "A1")

if __name__ == "__main__":
    unittest.main()
