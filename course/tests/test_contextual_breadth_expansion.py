"""EC-48: original productive expressions, context and distinct delayed recall."""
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

class ContextualBreadthExpansionTests(unittest.TestCase):
    def test_batch_has_unique_scoped_productive_senses_and_review(self):
        course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        senses=inventory(ROOT,"C1")
        by_id={s["id"]:s for s in senses}
        forms=Counter(normal(s["expression"]) for s in senses)
        observed=set()
        for level,total in (("A1",1024),("A2",624),("B1",441),("B2",364)):
            packs=[p for phase in load_all_packs(course,level=level).values()
                   for p in phase.values() if p["id"].startswith(level.lower()+".extra.frequency_")]
            self.assertEqual(len(packs),8)
            for pack in packs:
                self.assertEqual(len(pack["items"]),4)
                for item in pack["items"]:
                    sid=item["target"]
                    self.assertNotIn(sid,observed)
                    observed.add(sid)
                    sense=by_id[sid]
                    self.assertEqual(forms[normal(item["expression"])],1)
                    self.assertEqual(sense["level"],level)
                    self.assertEqual(sense["learning_target"],"productive_target")
                    for field in ("expression","meaning_ru","example"):
                        self.assertEqual(item[field],sense[field])
                    target=course.targets[sid]
                    self.assertIn(target["outcome_id"],course.phase_outcomes(level,pack["phase"]))
                    tasks=target["tasks"]
                    self.assertEqual(len(tasks),2)
                    self.assertEqual({t["phase"] for t in tasks},{"recognition","production"})
                    review=course.review_tasks[sid]
                    self.assertEqual(review["phase"],"production")
                    self.assertIn("___",review["prompt"])
                    self.assertNotIn(review["prompt"],[t["prompt"] for t in tasks])
                    production=next(t for t in tasks if t["phase"]=="production")
                    self.assertNotEqual(production["prompt"].split("). ",1)[-1],
                                        review["prompt"].split("). ",1)[-1])
            report=extension_inventory(course,level)
            self.assertEqual(report["lexical_bank_senses"],total)
            self.assertEqual(report["missing_introduction_sense_ids"],[])
        self.assertEqual(len(observed),128)
