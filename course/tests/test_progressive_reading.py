"""A2/B1 independent-context reading; no claim of independent proficiency."""
import json
import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse
from guided_transfer import load_transfer,public_task,grade_writing

class ProgressiveReadingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))

    def test_scoped_progression(self):
        for level,source_bounds,expected_phases in (
            ("A1",(35,80),{"01","02","03","04"}),
            ("A2",(80,150),{"01","03","04"}),
            ("B1",(140,240),{"01","02","03"}),
            ("B2",(200,450),{"01","02","03","04"})):
            tasks=[t for ts in load_transfer(self.course,level).values()
                   for t in ts if t["kind"]=="reading"]
            self.assertEqual(len(tasks),2*len(expected_phases))
            self.assertEqual({t["id"].split(".")[2] for t in tasks},expected_phases)
            for t in tasks:
                self.assertTrue(source_bounds[0]<=len(t["source_text"].split())<=source_bounds[1])
                p=public_task(t)
                self.assertIn(t["source_text"],p["stimulus"])
                self.assertEqual(p["word_range"],t["word_range"])
                self.assertEqual(p["options"],[])
                self.assertFalse({"criteria","answer","review_tip"}&set(p))

    def test_earlier_levels_have_comprehension_not_writing_grade(self):
        cases=[
            ("A1","Near the park. At a bookshop. She goes for walks."),
            ("A2","Rosa could not take the train because there was work on the railway. She visited a market and read a book in a cafe. In the end she enjoyed her day."),
            ("B1","The writer wanted to swim on a holiday by the sea. Other people in the class were nervous too, and the teacher started with breathing practice. The writer learned to swim a short distance and became more comfortable asking for help. Learning takes time.")
        ]
        for level,answer in cases:
            t=next(t for ts in load_transfer(self.course,level).values() for t in ts if t["kind"]=="reading")
            calls=[]
            def judge(system,user,schema):
                payload=json.loads(user)
                self.assertEqual(payload["level"],level)
                self.assertIn(level,system)
                self.assertIn("не оценивай грамматику",system.lower())
                self.assertEqual(payload["source_text"],t["source_text"])
                calls.append(payload["learner_text"])
                return json.dumps({k:{"status":"missing","evidence":""} for k in schema["required"]})
            self.assertEqual(grade_writing(t,"Short.",judge)["reason"],"word_range")
            copied=" ".join(t["source_text"].split()[:t["word_range"][0]+5])
            self.assertEqual(grade_writing(t,copied,judge)["reason"],"source_copy")
            self.assertEqual(calls,[])
            self.assertEqual(grade_writing(t,answer,judge)["status"],"needs_review")
            self.assertEqual(calls,[answer])
            self.assertEqual(grade_writing(t,answer,lambda *_:json.dumps({c["id"]:{"status":"demonstrated","evidence":"invented quotation"} for c in t["criteria"]}))["status"],"unavailable")
