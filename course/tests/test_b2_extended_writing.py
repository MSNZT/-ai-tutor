"""Extended B2 tasks retain per-task limits and the formative evidence boundary."""
import json
import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse
from guided_transfer import load_transfer,public_task,grade_writing,writing_limit

class B2ExtendedWritingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        cls.phases=load_transfer(cls.course,"B2")

    def test_scoped_extended_tasks_and_legacy_contract(self):
        self.assertEqual([len(ts) for ts in self.phases.values()],[5,10,8,9])
        extended=[t for ts in self.phases.values() for t in ts if t["kind"]=="writing" and "word_range" in t]
        self.assertEqual(len(extended),8)
        for t in extended:
            with self.subTest(task=t["id"]):
                self.assertEqual(t["word_range"],[140,190])
                self.assertEqual(writing_limit(t),4000)
                self.assertEqual(public_task(t)["max_chars"],4000)
                self.assertFalse({"criteria","answer","feedback"}&set(public_task(t)))
        legacy=self.phases["b2.phase.02"][2]
        self.assertEqual(writing_limit(legacy),1000)
        self.assertNotIn("word_range",public_task(legacy))

    def test_word_bounds_and_grounded_criteria(self):
        t=self.phases["b2.phase.01"][0]
        calls=[]
        def judge(system,user,schema):
            payload=json.loads(user)
            self.assertEqual(payload["level"],"B2")
            calls.append(payload["learner_text"])
            return json.dumps({key:{"status":"missing","evidence":""} for key in schema["required"]})
        answer=" ".join(["The coordinator must confirm the accommodation before the group leaves."]*15)
        self.assertGreater(len(answer),1000)
        self.assertTrue(140<=len(answer.split())<=190)
        self.assertEqual(grade_writing(t,"Too short.",judge)["reason"],"word_range")
        self.assertEqual(grade_writing(t,"x"*4001,judge)["reason"],"length")
        self.assertEqual(calls,[])
        self.assertEqual(grade_writing(t,answer,judge)["status"],"needs_review")
        self.assertEqual(calls,[answer])
        self.assertEqual(grade_writing(t,answer,lambda *_:json.dumps(
            {c["id"]:{"status":"demonstrated","evidence":"invented quotation"} for c in t["criteria"]}))["status"],"unavailable")
