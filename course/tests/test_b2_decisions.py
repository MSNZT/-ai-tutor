"""B2 guided phase and audio modality boundary; synthetic fixtures, not a pilot."""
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
from guided_presentation import load_presentation,load_step_presentation
from free_talk_a1 import DialogueB2,load_topics
from free_talk import available
from course_session import CourseSession
from guided_test_fixtures import complete_step_fixture,positive_judge
from ui_catalog import DEFAULT_PROFILE,public_dashboard

SIDE=json.loads((ROOT/"authoring/lessons/b2_decisions_authoring.json").read_bytes())

class B2DecisionsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        cls.plan=LessonPlan(cls.course,"B2","b2.phase.01")

    def test_scope_and_audio_boundary(self):
        plan=self.plan
        self.assertIsNone(plan.previous)
        self.assertEqual(plan.next_phase["id"],"b2.phase.02")
        self.assertEqual(len(plan.lessons),15)
        self.assertEqual(len(plan.steps),48)
        self.assertEqual(plan.digest,SIDE["route_sha256"])
        scope=set(self.course.phase_outcomes("B2",plan.phase))
        self.assertEqual(len(scope),12)
        self.assertEqual({o for l in plan.lessons for o in l["outcomes"]},scope)
        links=self.course.guided_skills.bindings[plan.route_id]
        conversations=self.course.guided_skills.conversations[plan.route_id]
        self.assertEqual(set(links)|set(conversations),set(plan.steps))
        self.assertFalse(set(links)&set(conversations))
        self.assertEqual(len(links),32)
        self.assertEqual(len(conversations),16)
        self.assertEqual(set(conversations),set(SIDE["fixtures"]))
        self.assertEqual(sum(len(x) for x in SIDE["fixtures"].values()),64)
        skills=self.course.guided_skills.skills
        exposed={skills[s].outcome for b in links.values() if b.evidence=="exposure"
                 for v in b.variants.values() for s in v}
        applied={skills[s].outcome for b in links.values() if b.evidence=="application"
                 for v in b.variants.values() for s in v}
        for sid,binding in conversations.items():
            step=plan.steps[sid][1]
            self.assertEqual(len(binding.components),len(step["cues"]))
            self.assertEqual(len(SIDE["fixtures"][sid]),len(step["cues"]))
            applied.add(self.course.targets[step["target"]]["outcome_id"])
        self.assertEqual(exposed,scope)
        self.assertEqual(applied,scope-{"en.b2.listening.01.o01"})
        self.assertEqual(len(SIDE["audio_drafts"]),2)
        for draft in SIDE["audio_drafts"]:
            self.assertEqual(draft["status"],"awaiting_distinct_reviewed_voices")
            self.assertEqual({s["speaker"] for s in draft["segments"]},{"A","B","C"})
            self.assertTrue(draft["criteria"])
        self.assertEqual(set(load_presentation(ROOT)[plan.route_id]),{l["id"] for l in plan.lessons})
        self.assertTrue(set(plan.steps)<=set(load_step_presentation(ROOT)))

    def test_synthetic_route_and_ungraded_conversation(self):
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"b2.sqlite"
            public_dashboard(db,ROOT)
            session=CourseSession(db,ROOT,allow_draft=True)
            b1=session.guided_planner(DEFAULT_PROFILE,"B1","b1.phase.01")
            prior=b1.history_snapshot()
            planner=session.guided_planner(DEFAULT_PROFILE,"B2","b2.phase.01")
            self.assertEqual(available(planner),((),{}))
            seen=set()
            while True:
                action=planner.next()
                if action["action"]=="guided_route_complete":
                    break
                step=action["step"]
                self.assertNotIn(step["id"],seen)
                seen.add(step["id"])
                if step["kind"]=="conversation":
                    turns=[]
                    for cue,response in zip(step["cues"],SIDE["fixtures"][step["id"]]):
                        turns.extend(({"role":"interlocutor","text":cue},
                                      {"role":"learner","text":response,"confirmed":True}))
                    result=planner.observe_conversation(step["id"],turns=turns,
                                     evaluate=positive_judge,transcript_reviewed=True,queue_reply=True)
                    self.assertTrue(result["accepted"],step["id"])
                    self.assertEqual(result["acoustic_status"],"not_assessed")
                    if step["closing"]:
                        self.assertEqual(planner.pending_reply()["text"],step["closing"])
                        planner.acknowledge_reply(step["id"])
                else:
                    complete_step_fixture(self,planner,step)
            self.assertEqual(len(seen),48)
            self.assertEqual(planner.completed(),seen)
            self.assertEqual(b1.history_snapshot(),prior)
            self.assertEqual(session.practice.history(DEFAULT_PROFILE),[])
            dashboard=public_dashboard(db,ROOT,level="B2")
            self.assertEqual(dashboard["totals"]["completed_steps"],48)
            self.assertEqual(dashboard["mastery_status"],"not_validated")
            self.assertEqual({t["id"] for t in dashboard["current"]["topics"]},
                             {t["id"] for t in SIDE["adaptive_topics"]}|{"b2_lexical_library"})
            self.assertEqual(len(dashboard["current"]["topics"]),5)

    def test_b2_adaptive_prompt_and_failure(self):
        topic=load_topics(self.course,"B2")[0]
        d=DialogueB2(topic,max_turns=2)
        self.assertEqual(d.start().spoken,(topic.opening,))
        def judge(system,user,schema):
            self.assertIn("не усложняй до C1",system)
            self.assertEqual(json.loads(user)["level"],"B2")
            return json.dumps({"reply":"What evidence would change your mind?",
                               "help_ru":"","action":"continue"})
        self.assertEqual(d.respond("{}",lambda *_:"{}").spoken,())
        self.assertEqual(d.count,0)
        self.assertIn("evidence",d.respond("I think the deadline is realistic.",judge).spoken[0])
        self.assertEqual(d.count,1)
        self.assertTrue(d.respond("The test results would help.",judge).finished)
