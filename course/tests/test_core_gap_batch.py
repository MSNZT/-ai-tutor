"""EC-50: reference-gap batch is real authored material, not imported word rows."""
import json
import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse
from guided_lexical_packs import load_all_packs
from lexical_completion import policy,canonical_form,report

class CoreGapBatchTests(unittest.TestCase):
    def test_batch_is_published_and_scoped(self):
        batch=json.loads((ROOT/"authoring/lexis/batches/core_gaps.json").read_bytes())
        course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        metric=report(ROOT)
        p=policy(ROOT)
        seen=set()
        for level,expected_packs in (("A1",20),("A2",14),("B1",10),("B2",6)):
            source=[x for x in batch["packs"] if x["level"]==level]
            self.assertEqual(len(source),expected_packs)
            packs={x["id"]:x for phase in load_all_packs(course,level=level).values()
                   for x in phase.values() if x["id"].startswith(level.lower()+".extra.batch_core_gaps_")}
            self.assertEqual(len(packs),expected_packs)
            for original in source:
                pack=packs[level.lower()+".extra.batch_core_gaps_"+original["slug"]]
                self.assertEqual(pack["phase"],original["phase"])
                self.assertEqual(pack["context"],original["context"])
                self.assertEqual(pack["question"],original["question"])
                self.assertEqual(len(pack["items"]),4)
                for item,expected in zip(pack["items"],original["items"]):
                    sid=item["target"]
                    h=canonical_form(item["expression"],p)
                    self.assertIsNotNone(h)
                    self.assertNotIn(h,seen)
                    seen.add(h)
                    self.assertIn(sid,metric["headwords"][h]["sense_ids"])
                    self.assertEqual(course.targets[sid]["outcome_id"],original["outcome_id"])
                    self.assertIn(original["outcome_id"],course.phase_outcomes(level,pack["phase"]))
                    sense=course.lesson(sid)["senses"][0]
                    self.assertEqual(sense["learning_target"],"productive_target")
                    for field in ("expression","example","meaning_ru"):
                        self.assertEqual(sense[field],expected[field])
                        self.assertEqual(item[field],expected[field])
                    tasks=course.targets[sid]["tasks"]
                    self.assertEqual({t["phase"] for t in tasks},{"recognition","production"})
                    production=next(t for t in tasks if t["phase"]=="production")
                    self.assertTrue(production["prompt"].endswith(expected["cloze"]))
                    recall=course.review_tasks[sid]
                    self.assertEqual(recall["phase"],"production")
                    self.assertTrue(recall["prompt"].endswith(expected["recall"]))
                    self.assertNotEqual(production["prompt"],recall["prompt"])
        self.assertEqual(len(seen),200)
        self.assertGreaterEqual(metric["levels"]["B2"]["cumulative_headwords"],1220)
