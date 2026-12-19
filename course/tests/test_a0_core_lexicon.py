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
    def test_core_gap_entries_have_taught_and_practiced_skills(self):
        course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        contract=json.loads((ROOT/"authoring"/"lessons"/"a0_core_lexicon.json").read_bytes())
        self.assertEqual(contract["schema_version"],1)
        plans={p.route_id:p for phase in course.trajectory["A0"]
               for p in (LessonPlan(course,"A0",phase["id"]),)}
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

if __name__=="__main__":
    unittest.main()
