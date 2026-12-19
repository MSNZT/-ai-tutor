"""A1 first authored phase, no implied level award."""
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse
from lesson_planner import LessonPlan
from guided_conversation import grade_components
from course_session import CourseSession

class A1PeopleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        cls.plan=LessonPlan(cls.course,"A1","a1.phase.01")

    def test_exact_phase_scope_and_skill_contracts(self):
        plan=self.plan
        self.assertEqual(len(plan.lessons),16)
        self.assertEqual(len(plan.steps),59)
        self.assertEqual({o for l in plan.lessons for o in l["outcomes"]},set(self.course.phase_outcomes("A1","a1.phase.01")))
        bindings=self.course.guided_skills.bindings[plan.route_id]
        conversations=self.course.guided_skills.conversations[plan.route_id]
        self.assertEqual(len(conversations),12)
        self.assertEqual(set(bindings)|set(conversations),set(plan.steps))
        self.assertTrue(all(s["kind"]=="conversation" for sid,(_,s) in plan.steps.items() if sid in conversations))
        self.assertEqual(plan.next_phase["id"],"a1.phase.02")
        self.assertGreater(len(conversations),sum(s["kind"]=="model" for _,s in plan.steps.values()))

    def test_open_conversation_accepts_non_modelled_evidence(self):
        step=self.plan.steps["a1_routine.03"][1]
        components=self.course.guided_skills.conversations[self.plan.route_id][step["id"]].components
        answers=["I wash my face and make breakfast.","At half past six."]
        history=[{"role":role,"text":text} for cue,answer in zip(step["cues"],answers) for role,text in (("interlocutor",cue),("learner",answer))]
        def judge(*args):
            import json
            return json.dumps({component.id:{"status":"demonstrated","evidence":answers[component.turn-1]} for component in components})
        result=grade_components(step,components,history,judge,"A1")
        self.assertTrue(result["accepted"])
        self.assertEqual(result["acoustic_status"],"not_assessed")

    def test_clean_database_can_start_a1_without_auto_award(self):
        with TemporaryDirectory() as tmp:
            session=CourseSession(Path(tmp)/"test.sqlite",ROOT,allow_draft=True)
            planner=session.guided_planner("a1-test","A1","a1.phase.01")
            action=planner.next()
            self.assertEqual(action["step"]["id"],"a1_routine.01")
            self.assertEqual(action["completed_steps"],0)
            self.assertEqual(session.practice.history("a1-test"),[])

    def test_targeted_grammar_dialogue_requires_actual_application(self):
        bindings=self.course.guided_skills.conversations[self.plan.route_id]
        question=self.plan.steps["a1_questions.04"][1]
        self.assertIn("спроси",question["instruction"])
        self.assertIn("Does your sister",bindings[question["id"]].components[1].criterion)
        self.assertEqual(question["closing"],"Yes, she does.")
        wh=self.plan.steps["a1_wh_questions.04"][1]
        self.assertIn("Where do you work?",bindings[wh["id"]].components[1].criterion)
        continuous=self.plan.steps["a1_continuous.04"][1]
        self.assertIn("Present Continuous",bindings[continuous["id"]].components[1].criterion)
        self.assertIn("I am cooking",bindings[continuous["id"]].components[1].criterion)
