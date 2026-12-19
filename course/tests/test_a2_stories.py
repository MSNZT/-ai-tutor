"""Structural A2 phase-one contracts; no acoustic or learner-level claims."""
import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse
from lesson_planner import LessonPlan
from guided_presentation import load_presentation,load_step_presentation

class A2StoriesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        cls.plan=LessonPlan(cls.course,"A2","a2.phase.01")

    def test_exact_scope_and_binding(self):
        plan=self.plan
        self.assertIsNone(plan.previous)
        self.assertEqual(plan.next_phase['id'],'a2.phase.02')
        self.assertEqual(len(plan.lessons),18)
        self.assertEqual(len(plan.steps),62)
        self.assertEqual({o for l in plan.lessons for o in l["outcomes"]},
                         set(self.course.phase_outcomes("A2",plan.phase)))
        bindings=self.course.guided_skills.bindings[plan.route_id]
        conversations=self.course.guided_skills.conversations[plan.route_id]
        self.assertEqual(set(bindings)|set(conversations),set(plan.steps))
        self.assertFalse(set(bindings)&set(conversations))
        self.assertEqual(len(conversations),14)
        self.assertEqual(sum(len(c.components) for c in conversations.values()),34)
        for sid, c in conversations.items():
            step=plan.steps[sid][1]
            self.assertEqual(len(c.components),len(step["cues"]))
            self.assertTrue(step["role_context"])
        self.assertEqual(set(load_presentation(ROOT)[plan.route_id]),{l["id"] for l in plan.lessons})
        self.assertTrue(set(plan.steps)<=set(load_step_presentation(ROOT)))

    def test_named_grammar_and_distinct_modalities(self):
        self.assertIn("Past Continuous",self.plan.lessons[0]["intro"])
        self.assertIn("Present Perfect",self.plan.steps["a2_experience.01"][1]["instruction"])
        self.assertEqual(self.plan.steps["a2_write_story.03"][1]["kind"],"write")
        self.assertEqual(self.plan.steps["a2_story_dialogue.02"][1]["kind"],"conversation")
        self.assertEqual(self.course.guided_skills.bindings[self.plan.route_id]["a2_story_sounds.02"].mode,"phonetic_rehearsal")


    def test_optional_new_material_and_grade_level(self):
        import json
        from guided_transfer import load_transfer,public_task,grade_writing
        tasks=load_transfer(self.course,"A2")["a2.phase.01"]
        self.assertEqual(len(tasks),5)
        self.assertEqual(sum(t["kind"]=="reading" for t in tasks),2)
        self.assertEqual(sum(t["kind"]=="writing" for t in tasks),2)
        from lesson_planner import normalize
        known={normalize(c) for _,s in self.plan.steps.values()
               for c in [s.get("cue",""),*s.get("cues",[])] if c}
        self.assertNotIn(normalize(tasks[0]["audio"]),known)
        self.assertNotIn("audio",public_task(tasks[0]))
        self.assertNotIn("criteria",public_task(tasks[1]))
        answer="Last Saturday I was travelling by train when I got a message. My friend was late. I waited in a cafe. Then we met. I felt relieved."
        def judge(system,user,schema):
            payload=json.loads(user)
            self.assertEqual(payload["level"],"A2")
            self.assertIn("A2",system)
            evidence={"background":"I was travelling by train when I got a message.",
                      "sequence":"I waited in a cafe. Then we met.",
                      "feeling":"I felt relieved.","coherence":answer}
            return json.dumps({k:{"status":"demonstrated","evidence":evidence[k]}
                               for k in schema["required"]})
        self.assertEqual(grade_writing(tasks[1],answer,judge)["status"],"demonstrated")
        self.assertEqual(grade_writing(tasks[1],answer,lambda *_:"{}")["status"],"unavailable")
        self.assertEqual(len(load_transfer(self.course)["a1.phase.01"]),4)


A2_RESPONSES={
    "a2_past_background.05": [
        "I was walking home at seven.",
        "At eight I was cooking dinner."
    ],
    "a2_past_interrupt.04": [
        "I was travelling by bus when I saw a friend.",
        "My friend called me while I was cooking."
    ],
    "a2_sequence.03": [
        "First I bought a ticket. Then I got on the train.",
        "After that I met a friend. Finally I went home."
    ],
    "a2_experience.05": [
        "Yes, I've been to Italy.",
        "Have you ever tried Japanese food?"
    ],
    "a2_recent.03": [
        "Yes, I've packed my bag.",
        "No, I haven't bought the tickets.",
        "Have you checked the weather?"
    ],
    "a2_already_yet.03": [
        "Yes, I've just arrived.",
        "I've already booked the tickets.",
        "I haven't booked the hotel yet."
    ],
    "a2_for_since.04": [
        "I've studied English for three months.",
        "I've lived here since 2023."
    ],
    "a2_perfect_or_past.03": [
        "Yes, I've been to Rome.",
        "I went there last year.",
        "I visited a museum and tried local food. I really enjoyed it."
    ],
    "a2_future.04": [
        "I'm going to visit a museum.",
        "I'm meeting Mia at three tomorrow.",
        "I'll close the window."
    ],
    "a2_used_to.03": [
        "I used to play football every day.",
        "Now I usually go for walks."
    ],
    "a2_reasons.03": [
        "I missed the meeting because the bus didn't come.",
        "Let's meet tomorrow because I'm free."
    ],
    "a2_money.03": [
        "I enjoy reading in my free time.",
        "I can afford the club because it costs twenty pounds and my budget is thirty."
    ],
    "a2_feelings.03": [
        "Mia was worried because she had an exam.",
        "She felt relieved because she passed it."
    ],
    "a2_story_dialogue.02": [
        "Last Saturday I went to a museum. First I looked at the paintings, then I had lunch.",
        "I was walking home when it started to rain, so I took a taxi.",
        "I was relieved because I got home safely.",
        "Next time I'm going to take an umbrella because the weather can change."
    ]
}

class A2StoriesFlowTests(unittest.TestCase):
    def test_synthetic_route_and_transfer_preserve_a1(self):
        import tempfile
        from course_session import CourseSession
        from lesson_planner import select_guided_phase
        from guided_test_fixtures import complete_step_fixture,positive_judge
        from guided_transfer import GuidedTransfer
        from ui_catalog import public_dashboard,DEFAULT_PROFILE
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"a2-flow.sqlite"
            public_dashboard(db,ROOT)
            session=CourseSession(db,ROOT,allow_draft=True)
            a1=session.guided_planner(DEFAULT_PROFILE,"A1","a1.phase.01")
            self.assertTrue(a1.observe("a1_routine.01",transcript="continue",
                                      confirmed=True,source="acknowledgement"))
            before=a1.history_snapshot()
            self.assertEqual(select_guided_phase(session.practice,DEFAULT_PROFILE,"A2"),"a2.phase.01")
            planner=session.guided_planner(DEFAULT_PROFILE,"A2","a2.phase.01")
            self.assertFalse(GuidedTransfer(planner).pending())
            seen=set()
            dialogue_turns=0
            while True:
                action=planner.next()
                if action["action"]=="guided_route_complete":
                    break
                step=action["step"]
                self.assertNotIn(step["id"],seen)
                seen.add(step["id"])
                if step["kind"]=="conversation":
                    turns=[]
                    responses=A2_RESPONSES[step["id"]]
                    for cue,response in zip(step["cues"],responses):
                        turns.extend(({"role":"interlocutor","text":cue},
                                      {"role":"learner","text":response,"confirmed":True}))
                    result=planner.observe_conversation(step["id"],turns=turns,
                                     evaluate=positive_judge,transcript_reviewed=True)
                    self.assertTrue(result["accepted"],step["id"])
                    self.assertEqual(result["acoustic_status"],"not_assessed")
                    dialogue_turns+=len(responses)
                else:
                    complete_step_fixture(self,planner,step)
            self.assertEqual(len(seen),62)
            self.assertEqual(dialogue_turns,34)
            self.assertTrue(GuidedTransfer(planner).pending())
            session=CourseSession(db,ROOT,allow_draft=True)
            reopened=session.guided_planner(DEFAULT_PROFILE,"A2","a2.phase.01")
            transfer=GuidedTransfer(reopened)
            self.assertEqual(reopened.completed(),seen)
            audio=transfer.offer()
            self.assertEqual(audio["kind"],"listening")
            self.assertTrue(transfer.presented(audio["id"]))
            self.assertEqual(transfer.resolve(audio["id"],answer=audio["answer"])["status"],"demonstrated")
            writing=transfer.offer()
            self.assertEqual(writing["kind"],"writing")
            self.assertTrue(transfer.skip_all())
            self.assertFalse(transfer.pending())
            self.assertEqual(reopened.completed(),seen)
            self.assertEqual(session.guided_planner(DEFAULT_PROFILE,"A1","a1.phase.01").history_snapshot(),before)
            self.assertEqual(session.practice.history(DEFAULT_PROFILE),[])
            dashboard=public_dashboard(db,ROOT,level="A2")
            self.assertEqual(dashboard["totals"]["completed_steps"],62)
            self.assertEqual(dashboard["totals"]["completed_lessons"],18)
            self.assertEqual(dashboard["mastery_status"],"not_validated")
            self.assertEqual({t["id"] for t in dashboard["current"]["topics"]},
                             {"a2_experiences","a2_story_plans","a2_lexical_library"})
            self.assertEqual(dashboard["phase"],"a2.phase.02")
            self.assertEqual(dashboard["current"]["lesson"]["id"],"a2_hotel_words")
