"""Final C1 phase: scoped formative practice, no independent mastery or acoustic inference."""
import json
import sys
import unittest
import tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse
from lesson_planner import LessonPlan,route_registry
from guided_transfer import load_transfer,public_task,writing_limit
from course_session import CourseSession
from guided_conversation import grade_conversation
from guided_test_fixtures import positive_judge
from free_talk_a1 import load_topics

SIDE=json.loads((ROOT/"authoring/lessons/c1_integration_authoring.json").read_bytes())

class C1IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        cls.plan=LessonPlan(cls.course,"C1","c1.phase.04")

    def test_all_phases_registered_without_mastery(self):
        c,p=self.course,self.plan
        self.assertEqual(len(route_registry(c)),24)
        self.assertEqual(p.digest,SIDE["route_sha256"])
        self.assertEqual(p.previous.route_id,"c1.interaction.v1")
        self.assertIsNone(p.next_phase)
        self.assertEqual(len(p.lessons),8)
        self.assertEqual(len(p.steps),24)
        scope=set(c.phase_outcomes("C1",p.phase))
        links=c.guided_skills.bindings[p.route_id]
        dialogs=c.guided_skills.conversations[p.route_id]
        self.assertEqual(len(links),16)
        self.assertEqual(len(dialogs),8)
        self.assertEqual(set(links)|set(dialogs),set(p.steps))
        self.assertFalse(set(links)&set(dialogs))
        skills=c.guided_skills.skills
        exposed={skills[s].outcome for b in links.values() if b.evidence=="exposure"
                 for v in b.variants.values() for s in v}
        applied={skills[s].outcome for b in links.values() if b.evidence=="application"
                 for v in b.variants.values() for s in v}
        self.assertEqual(exposed,scope)
        self.assertEqual(applied,scope-set(SIDE["preparation_only"]))
        self.assertEqual(sum(len(b.components) for b in dialogs.values()),27)
        self.assertEqual(len(load_topics(c,"C1")),16)
        self.assertEqual(set(SIDE["preparation_only"]),{d["outcome"] for d in SIDE["audio_drafts"]})

    def test_independent_writing_is_optional_formative(self):
        tasks=load_transfer(self.course,"C1")[self.plan.phase]
        self.assertEqual(len(tasks),4)
        self.assertEqual([writing_limit(t) for t in tasks],[1600,1600,4000,4000])
        for t in tasks:
            self.assertEqual(t["kind"],"writing")
            self.assertNotIn("criteria",public_task(t))
        self.assertEqual(public_task(tasks[-1])["word_range"],[260,330])

    def test_dialogue_no_acoustic_credit(self):
        with tempfile.TemporaryDirectory() as d:
            store=CourseSession(Path(d)/"c.sqlite",ROOT,allow_draft=True).practice
            for sid,b in self.course.guided_skills.conversations[self.plan.route_id].items():
                with self.subTest(step=sid):
                    step=self.plan.steps[sid][1]
                    self.assertEqual(len(b.components),len(SIDE["fixtures"][sid]))
                    history=[]
                    for cue,answer in zip(step["cues"],SIDE["fixtures"][sid],strict=True):
                        history.extend(({"role":"interlocutor","text":cue},
                                        {"role":"learner","text":answer,"confirmed":True}))
                    result=grade_conversation(store,step,history,positive_judge,level="C1",components=b.components)
                    self.assertTrue(result["accepted"])
                    self.assertEqual(result["acoustic_status"],"not_assessed")
                    self.assertFalse(grade_conversation(store,step,history,lambda *_:"{}",level="C1",components=b.components)["accepted"])
