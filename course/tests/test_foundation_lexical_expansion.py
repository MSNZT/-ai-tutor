"""Check newly published candidate senses against all teaching/review sources."""
import json
import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse
from guided_lexical_packs import load_all_packs
from a1_extension_audit import inventory

class FoundationLexicalExpansionTests(unittest.TestCase):
    def test_published_candidates_and_legacy_distinction(self):
        course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        draft=json.loads((ROOT/"authoring/lexis/core_foundation_expansion_draft.json").read_bytes())
        for level,expected in (("A1",25),("A2",19),("B1",8)):
            items=[s for p in draft["packs"] if p["level"]==level for s in p["items"]]
            published=[s for s in items if s["status"]=="published"]
            self.assertEqual(len(published),expected)
            targets={i["target"] for packs in load_all_packs(course,level=level).values() for p in packs.values() for i in p["items"]}
            for s in published:
                sid=s["sense_id"]
                self.assertIn(sid,targets)
                self.assertEqual(course.lesson(sid)["senses"][0]["expression"],s["expression"])
                self.assertIn(sid,course.review_tasks)
                self.assertIn(s["recall"],course.review_tasks[sid]["prompt"])
                self.assertEqual(len(course.targets[sid]["tasks"]),2)
            self.assertEqual(inventory(course,level)["missing_introduction_sense_ids"],[])
        skipped={s["expression"] for p in draft["packs"] for s in p["items"] if s["status"]!="published"}
        self.assertEqual(skipped,{"worried","comfortable","learn","useful"})
