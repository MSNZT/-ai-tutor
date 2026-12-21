"""Core-gap contract: actual compiled teaching and two distinct applications.

No count is evidence of mastery. This checks only the authored prerequisite,
modality and alternate-context review eligibility.
"""
import json
import sys
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from learning import PracticeCourse
from reader import CoursePackage
from lesson_planner import LessonPlan

class A0CoreLexiconTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        cls.plans={p.route_id:p for phase in cls.course.trajectory["A0"]
                   for p in (LessonPlan(cls.course,"A0",phase["id"]),)}

    def test_core_gap_entries_have_taught_and_practiced_skills(self):
        course=self.course
        plans=self.plans
        contract=json.loads((ROOT/"authoring"/"lessons"/"a0_core_lexicon.json").read_bytes())
        self.assertEqual(contract["schema_version"],1)
        seen=set()
        for row in contract["entries"]:
            with self.subTest(expression=row["expression"],skill=row["skill"]):
                plan=plans[row["route"]]
                self.assertNotIn(row["skill"],seen)
                seen.add(row["skill"])
                steps=list(plan.steps)
                binding=course.guided_skills.bindings[plan.route_id]
                source=binding[row["exposure"]]
                self.assertEqual(source.evidence,"exposure")
                self.assertTrue(all(row["skill"] in v for v in source.variants.values()))
                if row["lexical_target"]:
                    self.assertIn(row["lexical_target"],course.guided_skills.skills)
                expected="spoken_production" if row["category"]=="productive" else "written_reception"
                contexts=set()
                for sid in row["applications"]:
                    self.assertLess(steps.index(row["exposure"]),steps.index(sid))
                    b=binding[sid]
                    self.assertEqual((b.evidence,b.mode),("application",expected))
                    self.assertTrue(all(row["skill"] in v for v in b.variants.values()))
                    step=plan.steps[sid][1]
                    contexts.add((step["instruction"],step.get("stimulus",""),step["cue"]))
                self.assertGreaterEqual(len(contexts),2)
                if row["category"]=="receptive":
                    audio=row["listening_applications"]
                    self.assertGreaterEqual(len({plan.steps[sid][1]["cue"] for sid in audio}),2)
                    for sid in audio:
                        b=binding[sid]
                        self.assertEqual((b.evidence,b.mode),("application","synthesized_listening"))
                        self.assertTrue(all(row["skill"] in v for v in b.variants.values()))
                if row.get("contextual_application"):
                    step=plan.steps[row["contextual_application"]][1]
                    self.assertEqual(step["kind"],"respond")
                    self.assertTrue(step["cue"])

    def test_core_contact_reads_actual_data_from_two_forms(self):
        plan=self.plans["a0.personal.v1"]
        cases=(("07","Mia","Phone number","59124"),
               ("08","Sam","Address","10 King Street"),
               ("09","Ben","Email address","ben@example.com"))
        for suffix,person,field,value in cases:
            step=plan.steps["core_contact."+suffix][1]
            with self.subTest(step=step["id"]):
                forms=[dict(line.split(": ",1) for line in block.splitlines())
                       for block in step["stimulus"].split("\n\n")]
                self.assertEqual(len(forms),2)
                selected=next(form for form in forms if form["Name"]==person)
                other=next(form for form in forms if form["Name"]!=person)
                self.assertEqual(selected[field],value)
                self.assertIn(other[field],step["options"])
                self.assertIn(value,step["options"])
                self.assertTrue(plan.matches(step,value))
                self.assertFalse(plan.matches(step,other[field]))
                self.assertTrue(all(not plan.matches(step,option) for option in step["options"]
                                    if option!=value))

    def test_core_receptive_checks_mix_modalities_and_answer_positions(self):
        for route,lesson_id in (("a0.personal.v1","core_contact"),
                                ("a0.objects.v1","core_actions")):
            plan=self.plans[route]
            lesson=next(l for l in plan.lessons if l["id"]==lesson_id)
            steps=lesson["steps"]
            by_mode={kind:[s for s in steps if s["kind"]==kind]
                     for kind in ("read_choice","listen_choice")}
            with self.subTest(lesson=lesson_id):
                for group in by_mode.values():
                    self.assertGreaterEqual(len({s["options"].index(s["accept"][0]) for s in group}),3)
                    for step in group:
                        self.assertTrue(plan.matches(step,step["accept"][0]))
                        for option in step["options"]:
                            if option!=step["accept"][0]:
                                self.assertFalse(plan.matches(step,option))
                for step in by_mode["listen_choice"]:
                    self.assertEqual(step["stimulus"],"")
                    self.assertTrue(step["cue"])
                for prefix in ("hear_word_","hear_phrase_"):
                    group=[s for s in by_mode["listen_choice"] if prefix in s["id"]]
                    self.assertGreaterEqual(len({s["options"].index(s["accept"][0]) for s in group}),3)
                # Repeated recognition should not follow the original
                # exposure sequence or repeat the exact same target.
                bindings=self.course.guided_skills.bindings[route]
                last_skill=None
                switches=0
                last_mode=None
                for step in steps:
                    if step["kind"]=="model":
                        last_skill=None
                        last_mode=None
                        continue
                    binding=bindings[step["id"]]
                    skill=next(iter(binding.variants[step["accept"][0]]))
                    self.assertNotEqual(skill,last_skill,step["id"])
                    if last_mode is not None and step["kind"]!=last_mode:
                        switches+=1
                    last_skill=skill
                    last_mode=step["kind"]
                self.assertGreaterEqual(switches,6)

    def test_lexical_replies_accept_natural_forms_without_changing_fact(self):
        p=self.plans["a0.objects.v1"]
        cases=(
            ("core_people.07",("My brother.","He's my brother."),("My friend.","He's not my brother.")),
            ("core_people.08",("My friend.","She's my friend."),("My family.","He's my brother.")),
            ("core_people.09",("My family.","They're my family."),("My friend.","This is not my family.")),
            ("core_room.07",("It is a table.","This is a table.","A table."),("A chair.","It isn't a table.")),
            ("core_room.08",("It is a chair.","A chair."),("A window.","A chair is not here.")),
            ("core_room.09",("This is a window.","A window."),("A table.","It is not a window.")),
            ("core_colours.05",("Black.","It is black."),("White.","It is not black.")),
            ("core_colours.06",("White.","It is white."),("Black.","It is not white.")),
            ("core_order.05",("Can I have coffee, please?","I'd like coffee, please."),
             ("Can I have bread, please?","I don't want coffee.")),
            ("core_order.06",("I would like bread, please.","Can I have bread, please?"),
             ("Coffee, please.","I don't want bread.")),
        )
        for sid,valid,wrong in cases:
            step=p.steps[sid][1]
            with self.subTest(step=sid):
                for answer in valid:
                    self.assertEqual(p.matched_answer(step,answer),step["accept"][0])
                for answer in wrong:
                    self.assertFalse(p.matches(step,answer))
        p=self.plans["a0.personal.v1"]
        for sid,valid,wrong in (("core_when.05","Today, please.","Tomorrow, please."),
                                ("core_when.06","Tomorrow, please.","Today, please.")):
            self.assertTrue(p.matches(p.steps[sid][1],valid))
            self.assertFalse(p.matches(p.steps[sid][1],wrong))

if __name__=="__main__":
    unittest.main()
