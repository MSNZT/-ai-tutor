"""Lexical quota metric: distinguish headwords, senses and source gaps."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from lexical_completion import policy,headword,summarize,report,ranked_reference,efllex_reference,placement,reference_report

def sense(expression,level="A1",pos="noun",mode="productive_target",sid=None):
    return {"id":sid or expression+level,"expression":expression,"pos":pos,
            "level":level,"learning_target":mode}

class LexicalCompletionTests(unittest.TestCase):
    def setUp(self):
        self.p=policy(ROOT)

    def test_metric_collapses_only_explicit_forms(self):
        rows=[sense("parent","A0"),sense("parents"),sense("go","A0",pos="verb"),
              sense("go",pos="verb"),sense("give up",pos="phrasal_verb"),
              sense("one",pos="number"),sense("gonna",pos="contraction"),
              sense("grey"),sense("gray","A2"),sense("reliable","A2"),
              sense("reliability","B1"),sense("CV","B1"),sense("check-in","A2"),
              sense("word","A1",mode="receptive_first"),
              sense("word","B2",sid="second")]
        r=summarize(rows,self.p)
        self.assertEqual(r["levels"]["A0"]["cumulative_headwords"],2)
        self.assertEqual(r["levels"]["A1"]["cumulative_headwords"],4)
        self.assertEqual(r["levels"]["A1"]["cumulative_productive_headwords"],3)
        self.assertEqual(r["levels"]["B2"]["cumulative_headwords"],7)
        self.assertEqual(r["levels"]["B2"]["cumulative_productive_headwords"],7)
        self.assertEqual(r["headwords"]["word"]["productive_first_level"],"B2")
        self.assertFalse(r["b2_numeric_gate_met"])
        self.assertFalse(r["release_ready"])

    def test_real_inventory_budget(self):
        r=report(ROOT)
        self.assertEqual(r["levels"]["B2"]["target"],4000)
        self.assertEqual(r["levels"]["C1"]["target"],5000)
        self.assertEqual(r["b2_productive_minimum"],2500)
        for level,row in r["levels"].items():
            self.assertEqual(row["gap"],max(0,row["target"]-row["cumulative_headwords"]))
            self.assertLessEqual(row["cumulative_productive_headwords"],row["cumulative_headwords"])
        self.assertEqual(r["b2_productive_gap"],
                         max(0,2500-r["levels"]["B2"]["cumulative_productive_headwords"]))
        self.assertFalse(r["release_ready"])

    def test_ranked_csv_aliases_and_later(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"ngsl.csv"
            path.write_text("Word,Rank\nparents,10\nparent,2\nnew word,1\nGREY,3\n",encoding="utf8")
            rows,digest=ranked_reference(path,self.p)
            self.assertEqual([x["headword"] for x in rows],["parent","grey"])
            self.assertEqual(len(digest),64)
            self.assertEqual(placement(rows[0],{"parent":{"first_level":"B2"}},"A2"),
                             "later_only_review_placement")
            self.assertEqual(placement(rows[0],{},"A2"),"missing_exact_headword")
            path.write_text("word,rank\nparent,1\nparent,2\n",encoding="utf8")
            with self.assertRaisesRegex(ValueError,"duplicate"):
                ranked_reference(path,self.p)

    def test_efllex_aggregation_not_a_cefr_assignment(self):
        header="word\ttag\tlevel_freq@a1\tlevel_freq@a2\tlevel_freq@b1\tlevel_freq@b2\tlevel_freq@c1\ttotal_freq@total\n"
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"efllex.tsv"
            path.write_text(header+"parent\tNN\t3\t0\t0\t2\t0\t8\nparents\tNN\t2\t4\t0\t1\t0\t9\nparent\tVB\t0\t1\t0\t0\t1\t3\n",encoding="utf8")
            rows,digest=efllex_reference(path,self.p)
            self.assertEqual(len(rows),1)
            self.assertEqual(rows[0]["reference_pos"],["NN","VB"])
            self.assertEqual(rows[0]["band_max"]["A2"],4)
            self.assertEqual(rows[0]["total_max"],9)
            path.write_text(header+"word\tNN\tNaN\t0\t0\t0\t0\t1\n",encoding="utf8")
            with self.assertRaisesRegex(ValueError,"Invalid frequency"):
                efllex_reference(path,self.p)

    def test_combined_gap_queue_preserves_source_rank_and_current_level(self):
        with tempfile.TemporaryDirectory() as d:
            ngsl=Path(d)/"ngsl.csv"
            ngsl.write_text("word,rank\nparent,1\nendeavour,2\nunlistedtestword,3\n",encoding="utf8")
            r=reference_report(ROOT,"B2",ngsl=ngsl,limit=5)
            self.assertEqual([x["headword"] for x in r["candidate_rows"]],
                             ["endeavour","unlistedtestword"])
            self.assertEqual(r["candidate_rows"][0]["status"],"later_only_review_placement")
            self.assertEqual(r["candidate_rows"][1]["status"],"missing_exact_headword")

    def test_efllex_duplicate_pairs_merge_without_frequency_inflation(self):
        header="word\ttag\tlevel_freq@a1\tlevel_freq@a2\tlevel_freq@b1\tlevel_freq@b2\tlevel_freq@c1\ttotal_freq@total\n"
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"efllex.tsv"
            data=(header+"Parent\tNN\t3\t0\t0\t2\t0\t8\n"
                  "parent\tNN\t2\t4\t0\t1\t0\t9\n"
                  "parent\tNN\t2\t4\t0\t1\t0\t9\n"
                  "parent\tVB\t0\t1\t0\t0\t1\t3\n"
                  "parents\tNN\t1\t2\t1\t0\t0\t4\n")
            path.write_text(data,encoding="utf8")
            diagnostics={}
            rows,digest=efllex_reference(path,self.p,diagnostics=diagnostics)
            self.assertEqual(len(rows),1)
            self.assertEqual(rows[0]["headword"],"parent")
            self.assertEqual(rows[0]["reference_pos"],["NN","VB"])
            self.assertEqual(rows[0]["band_max"],{"A1":3.0,"A2":4.0,"B1":1.0,"B2":2.0,"C1":1.0})
            self.assertEqual(rows[0]["total_max"],9)
            self.assertEqual(diagnostics,{"source_rows":5,"duplicate_lemma_pos_rows":2,
                "excluded_or_zero_frequency_rows":0,"unique_lemma_pos_pairs":3,"canonical_headwords":1})
            import hashlib
            self.assertEqual(digest,hashlib.sha256(data.encode("utf8")).hexdigest())

    def test_efllex_invalid_rows_still_fail_including_duplicates(self):
        header="word\ttag\tlevel_freq@a1\tlevel_freq@a2\tlevel_freq@b1\tlevel_freq@b2\tlevel_freq@c1\ttotal_freq@total\n"
        good="parent\tNN\t3\t0\t0\t2\t0\t8\n"
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"efllex.tsv"
            for bad,error in (
                ("parent\tNN\tNaN\t0\t0\t2\t0\t8\n","Invalid frequency"),
                ("parent\tNN\t-1\t0\t0\t2\t0\t8\n","Invalid frequency"),
                ("\tNN\t1\t0\t0\t2\t0\t8\n","Missing EFLLex word"),
                ("parent\t\t1\t0\t0\t2\t0\t8\n","Missing EFLLex POS tag"),
                ("parent\tNN\t1\t0\t0\t2\t0\n","Unexpected TSV field count"),
            ):
                with self.subTest(error=error,bad=bad):
                    path.write_text(header+good+bad,encoding="utf8")
                    with self.assertRaisesRegex(ValueError,error+" at row 3"):
                        efllex_reference(path,self.p)
