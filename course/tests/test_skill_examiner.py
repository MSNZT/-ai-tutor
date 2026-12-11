import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from skill_examiner import SkillExaminer
from learning import PracticeCourse
from grading import TextGrader

class SkillExaminerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.e=SkillExaminer(ROOT,allow_draft=True)
    def test_role_for_new_context_not_old_or_public(self):
        mid="material.en.a1.speaking.02.o01.case"
        tasks=self.e.package.list_tasks(mid)
        self.assertEqual(len(tasks),3)
        first=self.e.role_for_task(tasks[0]["id"])
        last=self.e.role_for_task(tasks[2]["id"])
        self.assertNotEqual(first["content"],last["content"])
        self.assertIn("булочки",last["content"])
        self.assertNotIn("criterion",last)
        self.assertNotIn("private_context",tasks[2])
        self.assertNotIn("role",tasks[2])
        self.assertEqual(self.e.scorer_reference(tasks[2]["id"])["outcome_id"],"en.a1.speaking.02.o01")
    def test_speech_remains_blocked_in_text_grader(self):
        course=PracticeCourse(self.e.package)
        grader=TextGrader(course)
        tid="task.en.a1.speaking.02.o01.case.3"
        self.assertFalse(course.targets["en.a1.speaking.02.o01"]["text_ready"])
        self.assertEqual(grader.grade(tid,"Two rolls please.")["reason"],"unsupported_or_nontext_task")
        text="task.en.a1.pragmatics.01.o01.case.3"
        self.assertIn(text,grader.tasks)
        with self.assertRaisesRegex(ValueError,"not an interlocutor"):
            self.e.role_for_task(text)

    def test_all_speaking_pragmatics_transfer_roles(self):
        count=0
        for e in self.e.package.list_materials():
            if e["kind"]!="skill_case":
                continue
            lesson=self.e.package.material(e["id"])
            if lesson["domain"] not in ("speaking","pragmatics"):
                continue
            tasks=self.e.package.list_tasks(e["id"])
            self.assertEqual(len(tasks),3)
            last=tasks[-1]
            self.assertNotEqual(last["stimulus"],lesson["stimulus"])
            if last["modality"]=="speech":
                role=self.e.role_for_task(last["id"])
                self.assertNotEqual(role["content"],self.e.role_for_task(tasks[0]["id"])["content"])
                self.assertNotIn("criterion",role)
                count+=1
        self.assertEqual(count,39)
