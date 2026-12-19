"""C1 phase03: explicit scope, preparation-only audio and writing boundaries."""
import json
import sys
import unittest
import tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse
from lesson_planner import LessonPlan
from guided_transfer import load_transfer,public_task,writing_limit
from course_session import CourseSession
from guided_conversation import grade_conversation
from guided_test_fixtures import positive_judge

SIDE=json.loads((ROOT/"authoring/lessons/c1_interaction_authoring.json").read_bytes())

class C1InteractionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        cls.plan=LessonPlan(cls.course,"C1","c1.phase.03")

    def test_scope_and_preparation(self):
        p,c=self.plan,self.course
        self.assertEqual(p.digest,SIDE["route_sha256"])
        self.assertEqual(p.previous.route_id,"c1.sources.v1")
        self.assertEqual(len(p.lessons),21)
        self.assertEqual(len(p.steps),63)
        scope=set(c.phase_outcomes("C1",p.phase))
        links=c.guided_skills.bindings[p.route_id]
        dialogs=c.guided_skills.conversations[p.route_id]
        self.assertEqual(len(links),42)
        self.assertEqual(len(dialogs),21)
        self.assertEqual(set(links)|set(dialogs),set(p.steps))
        self.assertFalse(set(links)&set(dialogs))
        skills=c.guided_skills.skills
        exposed={skills[s].outcome for b in links.values() if b.evidence=="exposure"
                 for v in b.variants.values() for s in v}
        applied={skills[s].outcome for b in links.values() if b.evidence=="application"
                 for v in b.variants.values() for s in v}
        self.assertEqual(exposed,scope)
        self.assertEqual(applied,scope-set(SIDE["preparation_only"]))
        for sid,b in dialogs.items():
            step=p.steps[sid][1]
            self.assertEqual(len(b.components),3)
            self.assertEqual(len(SIDE["fixtures"][sid]),3)
            if step.get("review"):
                self.assertNotIn(step["target"],scope)

    def test_transfer_and_hidden_keys(self):
        tasks=load_transfer(self.course,"C1")[self.plan.phase]
        self.assertEqual(len(tasks),3)
        for t in tasks:
            self.assertEqual(t["kind"],"writing")
            self.assertNotIn("criteria",public_task(t))
        self.assertEqual(writing_limit(tasks[0]),4000)
        self.assertEqual(writing_limit(tasks[1]),4000)
        self.assertEqual(writing_limit(tasks[2]),1000)

    def test_fixed_dialogue_contract(self):
        with tempfile.TemporaryDirectory() as d:
            store=CourseSession(Path(d)/"c.sqlite",ROOT,allow_draft=True).practice
            for sid,b in self.course.guided_skills.conversations[self.plan.route_id].items():
                with self.subTest(step=sid):
                    step=self.plan.steps[sid][1]
                    history=[]
                    for cue,answer in zip(step["cues"],SIDE["fixtures"][sid],strict=True):
                        history.extend(({"role":"interlocutor","text":cue},
                                        {"role":"learner","text":answer,"confirmed":True}))
                    result=grade_conversation(store,step,history,positive_judge,level="C1",components=b.components)
                    self.assertTrue(result["accepted"])
                    self.assertEqual(result["acoustic_status"],"not_assessed")
