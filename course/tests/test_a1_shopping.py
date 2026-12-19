"""A1 shopping route: coverage, prerequisite, audio exposure and dialogue."""
import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse
from lesson_planner import LessonPlan

class A1ShoppingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        cls.plan=LessonPlan(cls.course,"A1","a1.phase.02")

    def test_scope_and_chain(self):
        p=self.plan
        self.assertEqual(p.previous.route_id,"a1.people.v1")
        self.assertEqual(p.next_phase["id"],"a1.phase.03")
        self.assertEqual(len(p.lessons),14)
        self.assertEqual(len(p.steps),53)
        self.assertEqual({o for l in p.lessons for o in l["outcomes"]},set(self.course.phase_outcomes("A1","a1.phase.02")))
        b=self.course.guided_skills.bindings[p.route_id]
        c=self.course.guided_skills.conversations[p.route_id]
        self.assertEqual(len(c),8)
        self.assertEqual(set(b)|set(c),set(p.steps))

    def test_audio_is_hidden_and_preceded_by_model(self):
        p=self.plan
        for l in p.lessons:
            seen=set()
            for s in l["steps"]:
                if s["kind"]=="model": seen.add(s["cue"])
                if s["kind"]=="listen_choice":
                    self.assertIn(s["cue"],seen)
                    self.assertEqual(s["stimulus"],"")
                    self.assertEqual(len(s["accept"]),1)

    def test_grammar_and_transfer_are_distinct(self):
        p=self.plan
        c=self.course.guided_skills.conversations[p.route_id]
        self.assertIn("How many",c["a1_shop_quantities.04"].components[0].criterion)
        self.assertIn("How much",c["a1_shop_quantities.04"].components[1].criterion)
        self.assertEqual(len(c["a1_shop_transfer.02"].components),4)

    def test_order_has_replacement_price_and_consistent_total(self):
        p=self.plan
        s=p.steps["a1_shop_order.02"][1]
        c=self.course.guided_skills.conversations[p.route_id][s["id"]].components
        self.assertEqual(len(c),5)
        self.assertIn("out of sandwiches",s["cues"][1])
        self.assertIn("seven pounds",s["cues"][4])
        self.assertIn("Soup £5",p.steps["a1_shop_order.01"][1]["stimulus"])
        self.assertIn("Tea £2",p.steps["a1_shop_order.01"][1]["stimulus"])
        self.assertEqual(len(self.course.guided_skills.conversations[p.route_id]["a1_shop_preferences.04"].components),3)
