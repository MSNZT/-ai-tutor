"""Basic everyday vocabulary expansion is a learning path, not mastery."""
import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse
from guided_lexical_packs import load_all_packs
from a1_extension_audit import inventory

class EverydayExpansionTests(unittest.TestCase):
    def test_new_contexts_have_retrieval_and_scope(self):
        course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        packs=[p for route in load_all_packs(course,level="A1").values()
               for p in route.values() if p["id"].startswith("a1.extra.foundation_")]
        self.assertEqual(len(packs),6)
        items=[i for p in packs for i in p["items"]]
        self.assertEqual(len({i["target"] for i in items}),24)
        for i in items:
            sid=i["target"]
            self.assertEqual(course.lesson(sid)["senses"][0]["expression"],i["expression"])
            self.assertEqual(len(course.targets[sid]["tasks"]),2)
            self.assertIn(sid,course.review_tasks)
        self.assertEqual(inventory(course,"A1")["missing_introduction_sense_ids"],[])
