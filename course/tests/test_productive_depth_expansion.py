"""EC-44: productive vocabulary, original contexts, scope and recall."""
import sys
import unittest
from collections import Counter
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse
from guided_lexical_packs import load_all_packs
from lexical_breadth_audit import inventory,normal
from a1_extension_audit import inventory as extension_inventory

class ProductiveDepthTests(unittest.TestCase):
    def test_depth_batch_is_scoped_unique_and_retrievable(self):
        course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        senses=inventory(ROOT,"C1")
        by_id={s["id"]:s for s in senses}
        forms=Counter(normal(s["expression"]) for s in senses)
        observed=set()
        for level,packs_count,total in (("A2",8,624),("B1",12,441),("B2",16,364)):
            packs=[p for phase in load_all_packs(course,level=level).values()
                   for p in phase.values() if p["id"].startswith(level.lower()+".extra.depth_")]
            self.assertEqual(len(packs),packs_count)
            for pack in packs:
                self.assertEqual(len(pack["items"]),4)
                for item in pack["items"]:
                    sid=item["target"]
                    self.assertNotIn(sid,observed)
                    observed.add(sid)
                    self.assertEqual(forms[normal(item["expression"])],1)
                    self.assertEqual(by_id[sid]["learning_target"],"productive_target")
                    self.assertEqual(by_id[sid]["expression"],item["expression"])
                    target=course.targets[sid]
                    self.assertIn(target["outcome_id"],course.phase_outcomes(level,pack["phase"]))
                    self.assertEqual(len(target["tasks"]),2)
                    review=course.review_tasks[sid]
                    self.assertEqual(review["phase"],"production")
                    self.assertIn("___",review["prompt"])
                    self.assertNotIn(review["prompt"],[t["prompt"] for t in target["tasks"]])
            report=extension_inventory(course,level)
            self.assertEqual(report["lexical_bank_senses"],total)
            self.assertEqual(report["missing_introduction_sense_ids"],[])
        self.assertEqual(len(observed),144)
