"""Targeted A0 lexical gaps: exact modeled prerequisites and honest credit."""
import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

from reader import CoursePackage
from learning import PracticeCourse
from lesson_planner import LessonPlan,normalize
from guided_composition import validate_composition
from guided_tutor import form_focused,flexible_response
from guided_presentation import load_step_presentation,presented_step


class A0ModelTransferTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        cls.objects=LessonPlan(cls.course,"A0","a0.phase.03")
        cls.exchange=LessonPlan(cls.course,"A0","a0.phase.04")

    def test_family_photographs_require_a_new_composition_not_repetition(self):
        prior=list(self.objects.prior_models)
        checked=0
        for sid,(_,step) in self.objects.steps.items():
            if step["kind"]=="model":
                prior.append(step)
            if not sid.startswith("family_transfer."):
                continue
            with self.subTest(step=sid):
                target=step["accept"][0]
                self.assertEqual(validate_composition(step,prior),target)
                self.assertNotIn(target,{m["accept"][0] for m in prior})
                self.assertEqual(step["cue"],"")
                self.assertTrue(form_focused(step))
                self.assertFalse(flexible_response(step))
                self.assertTrue(self.objects.matches(step,target))
                self.assertFalse(self.objects.matches(step,"this is my brother"))
                self.assertFalse(self.objects.matches(step,target.replace("is ","")))
                self.assertFalse(self.objects.matches(step,target.replace("my ","your ")))
                bad=dict(step,composition=dict(step["composition"],source="core_people.context_brother"))
                with self.assertRaises(ValueError):
                    validate_composition(bad,prior)
                missing=[m for m in prior if m["id"]!=step["composition"]["source"]]
                with self.assertRaises(ValueError):
                    validate_composition(step,missing)
                binding=self.course.guided_skills.bindings[self.objects.route_id][sid]
                self.assertEqual(binding.mode,"spoken_production")
                self.assertEqual(len(binding.variants[target]),1)
                checked+=1
        self.assertEqual(checked,3)

    def test_thirteen_missing_productive_senses_are_explicitly_checked(self):
        targets={
            "family_transfer.01":"sense.en.a0.lexis.03.o01.001",
            "family_transfer.02":"sense.en.a0.lexis.03.o01.006",
            "family_transfer.03":"sense.en.a0.lexis.03.o01.008",
            "household_transfer.01":"sense.en.a0.lexis.03.o01.022",
            "household_transfer.02":"sense.en.a0.lexis.03.o01.020",
            "household_transfer.03":"sense.en.a0.lexis.03.o01.004",
            "household_transfer.04":"sense.en.a0.lexis.03.o02.005",
            "household_transfer.05":"sense.en.a0.lexis.03.o02.006",
            "social_transfer.01":"sense.en.a0.lexis.01.o02.004",
            "social_transfer.02":"sense.en.a0.lexis.04.o02.005",
            "social_transfer.03":"sense.en.a0.lexis.04.o02.006",
            "social_transfer.04":"sense.en.a0.lexis.04.o02.003",
            "social_transfer.05":"sense.en.a0.lexis.04.o02.001",
        }
        patches=load_step_presentation(ROOT)
        for sid,sense in targets.items():
            plan=self.exchange if sid.startswith("social") else self.objects
            step=plan.steps[sid][1]
            binding=self.course.guided_skills.bindings[plan.route_id][sid]
            self.assertEqual(binding.evidence,"application")
            self.assertEqual(binding.mode,"spoken_production")
            self.assertTrue(all(sense in values for values in binding.variants.values()))
            presentation=presented_step(patches,step)
            self.assertIn("английск",presentation["instruction"])
            for answer in step["accept"]:
                self.assertNotIn(normalize(answer),normalize(presentation["instruction"]))
                self.assertNotIn(normalize(answer),normalize(step["cue"]))
                self.assertTrue(plan.matches(step,answer))
        self.assertEqual(len(set(targets.values())),13)

    def test_polite_alternatives_preserve_the_target_sense(self):
        plan=self.objects
        for sid,answer,wrong in (
            ("household_transfer.01","I'd like a cup.","I want a book."),
            ("household_transfer.04","Please open the door.","Please close the door."),
            ("household_transfer.05","Close the book, please.","Close the door, please."),
        ):
            self.assertTrue(plan.matches(plan.steps[sid][1],answer),sid)
            self.assertFalse(plan.matches(plan.steps[sid][1],wrong),sid)

    def test_social_replies_have_specific_targets_without_crediting_thanks_implicitly(self):
        plan=self.exchange
        step=plan.steps["social_transfer.03"][1]
        binding=self.course.guided_skills.bindings[plan.route_id][step["id"]]
        thanks="sense.en.a0.lexis.01.o02.002"
        self.assertNotIn(thanks,binding.variants["i'm fine"])
        self.assertIn(thanks,binding.variants["i'm fine thanks"])
        self.assertTrue(plan.matches(step,"I am fine, thanks."))
        self.assertTrue(plan.matches(step,"I'm fine."))
        self.assertFalse(plan.matches(step,"How are you?"))
        self.assertFalse(plan.matches(step,"I'm tired."))
        self.assertFalse(plan.matches(plan.steps["social_transfer.01"][1],"thank you"))
        self.assertTrue(plan.matches(plan.steps["social_transfer.01"][1],"You are welcome"))


if __name__=="__main__":
    unittest.main()
