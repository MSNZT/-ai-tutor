"""EC-41: original common vocabulary, scoped and separately retrievable."""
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

class LargeLexicalExpansionTests(unittest.TestCase):
    def test_registered_original_senses_and_delayed_retrieval(self):
        course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        senses=inventory(ROOT,"C1")
        by_id={s["id"]:s for s in senses}
        forms=Counter(normal(s["expression"]) for s in senses)
        all_targets=set()
        for level,pack_count,sense_count,total in (
                ("A1",10,40,1024),("A2",7,28,624),("B1",7,28,441)):
            packs=[p for route in load_all_packs(course,level=level).values()
                   for p in route.values()
                   if p["id"].startswith(level.lower()+".extra.breadth_")]
            self.assertEqual(len(packs),pack_count)
            items=[i for p in packs for i in p["items"]]
            self.assertEqual(len(items),sense_count)
            for item in items:
                sid=item["target"]
                self.assertNotIn(sid,all_targets)
                all_targets.add(sid)
                self.assertEqual(by_id[sid]["expression"],item["expression"])
                self.assertEqual(forms[normal(item["expression"])],1)
                self.assertEqual(by_id[sid]["learning_target"],"productive_target")
                self.assertEqual(len(course.targets[sid]["tasks"]),2)
                self.assertEqual(course.review_tasks[sid]["phase"],"production")
                self.assertIn("___",course.review_tasks[sid]["prompt"])
            summary=extension_inventory(course,level)
            self.assertEqual(summary["lexical_bank_senses"],total)
            self.assertEqual(summary["missing_introduction_sense_ids"],[])
        self.assertEqual(len(all_targets),96)
