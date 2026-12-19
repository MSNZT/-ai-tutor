"""Phase03 scope, dialogue and writing-transfer contracts."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from lesson_planner import LessonPlan
from course_session import CourseSession
from guided_conversation import grade_conversation
from guided_transfer import load_transfer,public_task
from guided_test_fixtures import positive_judge,complete_step_fixture
from ui_catalog import DEFAULT_PROFILE,public_dashboard

SIDE=json.loads((ROOT/"authoring/lessons/b2_arguments_authoring.json").read_bytes())

class B2ArgumentsTests(unittest.TestCase):
    def test_exact_scope_and_contracts(self):
        with tempfile.TemporaryDirectory() as d:
            store=CourseSession(Path(d)/"b2.sqlite",ROOT,allow_draft=True).practice
            course=store.course
            plan=LessonPlan(course,"B2","b2.phase.03")
            self.assertEqual(plan.digest,SIDE["route_sha256"])
            self.assertEqual(len(plan.lessons),21)
            self.assertEqual(len(plan.steps),63)
            scope=set(course.phase_outcomes("B2",plan.phase))
            links=course.guided_skills.bindings[plan.route_id]
            bindings=course.guided_skills.conversations[plan.route_id]
            self.assertEqual(set(links)|set(bindings),set(plan.steps))
            self.assertEqual(len(links),42)
            self.assertEqual(len(bindings),21)
            for evidence in ("exposure","application"):
                applied={course.guided_skills.skills[s].outcome for b in links.values()
                         if b.evidence==evidence for v in b.variants.values() for s in v}
                self.assertEqual(applied,scope)
            for sid,binding in bindings.items():
                with self.subTest(step=sid):
                    step=plan.steps[sid][1]
                    history=[]
                    for cue,response in zip(step["cues"],SIDE["fixtures"][sid],strict=True):
                        history.extend(({"role":"interlocutor","text":cue},
                                        {"role":"learner","text":response,"confirmed":True}))
                    result=grade_conversation(store,step,history,positive_judge,level="B2",components=binding.components)
                    self.assertTrue(result["accepted"])
                    self.assertEqual(result["acoustic_status"],"not_assessed")
            tasks=load_transfer(course,"B2")[plan.phase]
            self.assertEqual(len(tasks),8)
            self.assertEqual(sum(t["kind"]=="writing" for t in tasks),6)
            self.assertEqual(sum(t["kind"]=="reading" for t in tasks),2)
            for t in tasks:
                self.assertFalse({"criteria","answer","feedback"}&set(public_task(t)))
