"""Batch authoring must fail before mutating existing learner content."""
import copy
import json
import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from lexical_batch import plan,run,in_context
from lexical_completion import report

def fixture():
    return {"schema_version":1,"id":"regression","provenance":"original_project_draft","packs":[{
      "level":"A1","phase":"a1.phase.01","outcome_id":"en.a1.lexis.01.o01",
      "slug":"house","title":"Дом","scene":"Описываем дом.",
      "context":"There is a fixturechimney on the roof and a fixturedoormat at the door.",
      "question":"What can you see outside the house?",
      "items":[{"expression":"fixturechimney","meaning_ru":"дымоход","pos":"noun",
                "example":"Smoke comes out of the fixturechimney.","cloze":"The house has a tall ___.",
                "recall":"The birds are sitting on the ___."},
               {"expression":"fixturedoormat","meaning_ru":"коврик у двери","pos":"noun",
                "example":"Wipe your shoes on the fixturedoormat.","cloze":"There is a new ___ outside.",
                "recall":"Please leave the key under the ___."}]
    }]}

class LexicalBatchTests(unittest.TestCase):
    def test_plan_and_scope(self):
        p=plan(ROOT,fixture())
        self.assertEqual(len(p),1)
        self.assertEqual(len(p[0]["items"]),2)
        self.assertTrue(p[0]["id"].startswith("a1.extra.batch_"))
        self.assertTrue(all(i["id"].startswith("sense.en.a1.lexis.01.o01.") for i in p[0]["items"]))
        self.assertTrue(in_context("baby","The babies are here."))
        self.assertTrue(in_context("check-in","Check-in starts now."))

    def test_invalid_items_do_not_change_manifest(self):
        before=(ROOT/"manifest.json").read_bytes()
        for change in ("duplicate","scope","leak","same","source","context","alias"):
            b=fixture()
            pack=b["packs"][0]
            item=pack["items"][0]
            if change=="duplicate":
                item["expression"]="house"
            elif change=="scope":
                pack["phase"]="a1.phase.02"
            elif change=="leak":
                item["cloze"]="The fixturechimney is near the ___."
            elif change=="same":
                item["recall"]=item["cloze"]
            elif change=="source":
                b["provenance"]="copied_dictionary"
            elif change=="context":
                pack["context"]="A house has a fixturedoormat."
            elif change=="alias":
                item["expression"]="parents"
            with self.subTest(change=change),self.assertRaises(ValueError):
                plan(ROOT,b)
        self.assertEqual((ROOT/"manifest.json").read_bytes(),before)

    def test_full_dry_run_does_not_publish(self):
        before=(ROOT/"manifest.json").read_bytes()
        result=run(ROOT,fixture())
        self.assertFalse(result["applied"])
        self.assertEqual(result["new_headwords"],2)
        self.assertEqual(result["after"]["B2"]["cumulative_headwords"],
                         result["before"]["B2"]["cumulative_headwords"]+2)
        self.assertEqual((ROOT/"manifest.json").read_bytes(),before)
