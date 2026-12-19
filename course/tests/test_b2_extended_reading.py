"""Extended B2 reading is comprehension practice, not independent writing mastery."""
import json
import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse
from guided_transfer import load_transfer,public_task,grade_writing,writing_limit

class B2ExtendedReadingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        cls.tasks=[t for ts in load_transfer(course,"B2").values() for t in ts if t["kind"]=="reading"]

    def test_scoped_genres_and_public_passage(self):
        self.assertEqual(len(self.tasks),8)
        self.assertEqual({t["id"].split(".")[2] for t in self.tasks},{"01","02","03","04"})
        for t in self.tasks:
            self.assertTrue(t["outcome"].startswith("en.b2.reading."))
            self.assertTrue(200<=len(t["source_text"].split())<=450)
            public=public_task(t)
            self.assertIn(t["source_text"],public["stimulus"])
            self.assertEqual(public["options"],[])
            self.assertEqual(public["word_range"],[70,130])
            self.assertEqual(writing_limit(t),1600)
            self.assertFalse({"criteria","answer","feedback","review_tip"}&set(public))

    def test_source_copy_short_answer_and_grounded_semantics(self):
        t=self.tasks[0]
        calls=[]
        def judge(system,user,schema):
            payload=json.loads(user)
            self.assertEqual(payload["source_text"],t["source_text"])
            self.assertIn("не оценивай грамматику",system.lower())
            calls.append(payload["learner_text"])
            return json.dumps({k:{"status":"missing","evidence":""} for k in schema["required"]})
        copied=" ".join(t["source_text"].split()[:80])
        self.assertEqual(grade_writing(t,copied,judge)["reason"],"source_copy")
        self.assertEqual(grade_writing(t,"Very short.",judge)["reason"],"word_range")
        self.assertEqual(calls,[])
        answer=("The service seems useful, but the number of loans is not the same as the number of people who borrowed equipment. "
                "The figures cannot show whether borrowing prevented purchases. Some residents cannot attend on Saturday, so the opening times may affect who benefits from the project. "
                "Before expanding the scheme, the library should ask visitors why they come and try a weekday demonstration to see whether it helps people who currently miss the sessions.")
        self.assertEqual(grade_writing(t,answer,judge)["status"],"needs_review")
        self.assertEqual(calls,[answer])
        self.assertEqual(grade_writing(t,answer,lambda *_:json.dumps({c["id"]:{"status":"demonstrated","evidence":"invented quotation"} for c in t["criteria"]}))["status"],"unavailable")
