"""C1 phase01: explicit evidence, synthetic dialogue and transfer contracts."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse
from lesson_planner import LessonPlan
from course_session import CourseSession
from guided_conversation import grade_conversation
from guided_transfer import load_transfer,public_task
from guided_test_fixtures import positive_judge
from free_talk_a1 import DialogueC1,load_topics
from ui_catalog import DEFAULT_PROFILE,public_dashboard

SIDE=json.loads((ROOT/"authoring/lessons/c1_precision_authoring.json").read_bytes())

class C1PrecisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        cls.plan=LessonPlan(cls.course,"C1","c1.phase.01")

    def test_exact_scope_and_modality_contract(self):
        course,plan=self.course,self.plan
        self.assertEqual(plan.digest,SIDE["route_sha256"])
        self.assertIsNone(plan.previous)
        self.assertEqual(len(plan.lessons),17)
        self.assertEqual(len(plan.steps),53)
        scope=set(course.phase_outcomes("C1",plan.phase))
        self.assertEqual(len(scope),15)
        links=course.guided_skills.bindings[plan.route_id]
        bindings=course.guided_skills.conversations[plan.route_id]
        self.assertEqual(set(links)|set(bindings),set(plan.steps))
        self.assertFalse(set(links)&set(bindings))
        self.assertEqual(len(links),36)
        self.assertEqual(len(bindings),17)
        self.assertEqual(sum(len(x) for x in SIDE["fixtures"].values()),66)
        skills=course.guided_skills.skills
        exposed={skills[s].outcome for b in links.values() if b.evidence=="exposure"
                 for v in b.variants.values() for s in v}
        applied={skills[s].outcome for b in links.values() if b.evidence=="application"
                 for v in b.variants.values() for s in v}
        for sid,binding in bindings.items():
            step=plan.steps[sid][1]
            self.assertEqual(len(binding.components),len(step["cues"]))
            self.assertEqual(len(SIDE["fixtures"][sid]),len(step["cues"]))
            applied.add(course.targets[step["target"]]["outcome_id"])
        self.assertEqual(exposed,scope)
        rehearsal={"en.c1.phonology.01.o01"}
        self.assertEqual(applied,scope-rehearsal)
        self.assertTrue(rehearsal<={skills[sid].outcome for b in links.values()
                                   if b.mode=="phonetic_rehearsal" and b.evidence=="exposure"
                                   for v in b.variants.values() for sid in v})
        self.assertFalse(any(b.mode=="phonetic_rehearsal" and b.evidence=="application"
                             for b in links.values()))
        self.assertEqual({skills[s].outcome for b in links.values()
                          if b.evidence=="application" and b.mode=="synthesized_listening"
                          for v in b.variants.values() for s in v},
                         {"en.c1.listening.02.o01"})
        self.assertEqual({skills[s].outcome for b in links.values()
                          if b.evidence=="application" and b.mode=="phonetic_rehearsal"
                          for v in b.variants.values() for s in v},
                         set())
        tasks=load_transfer(course,"C1")[plan.phase]
        self.assertEqual(len(tasks),4)
        self.assertEqual(sum(t["kind"]=="listening" for t in tasks),1)
        for task in tasks:
            self.assertFalse({"audio","answer","criteria","feedback"}&set(public_task(task)))
            if task["kind"]=="listening":
                self.assertNotIn(task["audio"],{s.get("cue") for _,s in plan.steps.values()})
                self.assertFalse(public_task(task)["stimulus"])

    def test_dialogue_rubrics_are_formative_only(self):
        with tempfile.TemporaryDirectory() as d:
            store=CourseSession(Path(d)/"c1.sqlite",ROOT,allow_draft=True).practice
            for sid,binding in self.course.guided_skills.conversations[self.plan.route_id].items():
                with self.subTest(step=sid):
                    step=self.plan.steps[sid][1]
                    history=[]
                    for cue,response in zip(step["cues"],SIDE["fixtures"][sid],strict=True):
                        history.extend(({"role":"interlocutor","text":cue},
                                        {"role":"learner","text":response,"confirmed":True}))
                    result=grade_conversation(store,step,history,positive_judge,level="C1",components=binding.components)
                    self.assertTrue(result["accepted"])
                    self.assertEqual(result["acoustic_status"],"not_assessed")
                    self.assertFalse(grade_conversation(store,step,history,lambda *_:"{}",level="C1",components=binding.components)["accepted"])
            self.assertEqual(store.history(DEFAULT_PROFILE),[])

    def test_c1_free_talk_uses_level_specific_policy(self):
        topic=load_topics(self.course,"C1")[0]
        self.assertEqual(len(load_topics(self.course,"C1")),16)
        dialogue=DialogueC1(topic,max_turns=2)
        dialogue.start()
        def evaluate(system,user,schema):
            self.assertIn("C1",system)
            self.assertEqual(json.loads(user)["level"],"C1")
            return json.dumps({"reply":"What would count as fair access?","help_ru":"","action":"continue"})
        result=dialogue.respond("I think demand alone is an insufficient criterion.",evaluate)
        self.assertFalse(result.finished)
        self.assertEqual(result.spoken,("What would count as fair access?",))
