import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse
from presentation import TeachingPresentation

class TeachingPresentationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        cls.p=TeachingPresentation(cls.c)
    def action(self,target,mode="new"):
        return {"action":"teach","target":target,"teaching_mode":mode}
    def test_all_a0_goals_have_separate_learner_guides(self):
        self.assertEqual(len(self.p.guides),57)
        for t in self.c.targets.values():
            if t["level"]=="A0":
                g=self.p.for_action(self.action(t["id"]))
                self.assertTrue(g["lines"])
                self.assertNotIn(self.c.lesson(t["id"])["instructions"],g["lines"])
    def test_grammar_detail_retained_not_dumped(self):
        oid="en.a0.grammar.01.o01"
        g=self.p.for_action(self.action(oid))
        self.assertEqual(len(g["lines"]),2)
        self.assertGreaterEqual(len(g["details"]),4)
        self.assertTrue(any("Подлежащее" in x for x in g["details"]))
        self.assertNotIn("tasks",g)
        self.assertNotIn("criterion",g)
    def test_single_sense_and_revisit(self):
        oid="sense.en.a0.lexis.01.o01.001"
        g=self.p.for_action(self.action(oid,"brief_revisit"))
        self.assertEqual(g["title"],"hello")
        self.assertTrue(g["lines"][0].startswith("Вспомним:"))
        self.assertEqual(len(g["lines"]),2)
        self.assertEqual(g["details"],[])
    def test_listening_guide_not_private_script(self):
        g=self.p.for_action(self.action("en.a0.listening.02.o01"))
        self.assertNotIn("Hi there!",str(g))
        self.assertNotIn("See you later!",str(g))
        self.assertNotIn("clip_id",g)
