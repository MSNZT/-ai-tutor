"""The audit distinguishes a canonical expression, embedded form and missing target."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from lexical_breadth_audit import inventory,report,probe_status,rank_reference

class LexicalBreadthAuditTests(unittest.TestCase):
    def test_real_inventory_counts(self):
        r,forms=report(ROOT,"B2")
        self.assertEqual(r["sense_records"],2931)
        self.assertEqual(r["nonnumber_sense_records"],2830)
        self.assertEqual(r["levels"]["A0"]["sense_records"],478)
        self.assertIn("get",forms) # review key may be an inflected form
        self.assertIn("make",forms)
        self.assertEqual(report(ROOT,"C1")[0]["sense_records"],3159)

    def test_reference_and_phrase_boundaries(self):
        forms={"make","make a mistake","i don't understand"}
        self.assertEqual(probe_status("make",forms),"exact_expression_target")
        self.assertEqual(probe_status("understand",forms),"inside_multiword_target")
        self.assertEqual(probe_status("under",forms),"no_exact_or_embedded_target")
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"reference.tsv"
            p.write_text("word\ttag\tA1\tB2\nmake\tVB\t20\t30\nunderstand\tVB\t5\t9\nquiet\tJJ\t15\t3\nquiet\tJJ\t8\t4\n",encoding="utf8")
            rows=rank_reference(p,forms,word_column="word",pos_column="tag",frequency_columns=["A1","B2"],limit=10)
            self.assertEqual([x["expression"] for x in rows],["quiet","understand"])
            self.assertEqual(rows[1]["target_status"],"inside_multiword_target")
            with self.assertRaises(ValueError):
                rank_reference(p,forms,word_column="word",pos_column="tag",frequency_columns=["unknown"],limit=10)

    def test_hash_failure(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/"lexis.json").write_text("{}",encoding="utf8")
            (root/"manifest.json").write_text(json.dumps({"materials":[{"kind":"lexical_unit","path":"lexis.json","sha256":"0"*64}]}),encoding="utf8")
            with self.assertRaisesRegex(ValueError,"hash mismatch"):
                inventory(root)
