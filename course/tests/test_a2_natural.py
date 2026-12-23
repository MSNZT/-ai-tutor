"""A2 final guided phase; structural and synthetic formative checks."""
import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse
from lesson_planner import LessonPlan,normalize,route_registry
from guided_conversation import validate_step
from guided_transfer import load_transfer,public_task
from guided_presentation import load_presentation,load_step_presentation

RESPONSES={
    "a2_collocations_daily.03": [
        "Let's make a plan first.",
        "Sure, I can do the shopping.",
        "I'd like to have a rest."
    ],
    "a2_collocations_services.03": [
        "I'd like to make an appointment for Friday.",
        "I'm having trouble opening a file.",
        "Yes, that works for me. Could you confirm the time?"
    ],
    "a2_word_formation.04": [
        "The teacher was very helpful.",
        "The chair was uncomfortable.",
        "You could give us more information about the timetable."
    ],
    "a2_articles_general.04": [
        "I bought a charger and a cable.",
        "The charger doesn't work. The cable is fine.",
        "Yes, I have the receipt."
    ],
    "a2_as_as.03": [
        "The bus is as expensive as the train.",
        "No, it's not as fast as the train.",
        "I'd choose the train because it takes less time."
    ],
    "a2_informal_more.03": [
        "Sure, I'd love to.",
        "How about three in the afternoon?",
        "Of course. Talk to you later!"
    ],
    "a2_read_email.04": [
        "Lucy can't come on Saturday, but she's free for lunch on Sunday.",
        "No, we need to ask him.",
        "Let's check with Tom first."
    ],
    "a2_audio_clarify.06": [
        "I received a message. My parcel is coming on Tuesday between nine and eleven.",
        "At the main entrance.",
        "What should I do if I'm not at home?"
    ]
}

class A2NaturalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        cls.plan=LessonPlan(cls.course,"A2","a2.phase.04")

    def test_exact_scope_and_review_bindings(self):
        plan=self.plan
        self.assertEqual(plan.previous.phase,"a2.phase.03")
        self.assertIsNone(plan.next_phase)
        self.assertEqual(len(plan.lessons),12)
        self.assertEqual(len(plan.steps),49)
        self.assertEqual({o for l in plan.lessons for o in l["outcomes"]},
                         set(self.course.phase_outcomes("A2",plan.phase)))
        bindings=self.course.guided_skills.bindings[plan.route_id]
        conversations=self.course.guided_skills.conversations[plan.route_id]
        self.assertEqual(set(bindings)|set(conversations),set(plan.steps))
        self.assertFalse(set(bindings)&set(conversations))
        self.assertEqual(len(conversations),8)
        self.assertEqual(set(conversations),set(RESPONSES))
        for sid,c in conversations.items():
            step=plan.steps[sid][1]
            self.assertTrue(step["review"])
            self.assertEqual(len(c.components),len(step["cues"]))
            self.assertEqual(len(RESPONSES[sid]),len(step["cues"]))
        self.assertEqual(set(load_presentation(ROOT)[plan.route_id]),{l["id"] for l in plan.lessons})
        self.assertTrue(set(plan.steps)<=set(load_step_presentation(ROOT)))

    def test_review_is_explicit_and_never_grants_new_scope(self):
        lesson,step=next((l,s) for l,s in self.plan.steps.values() if s["kind"]=="conversation")
        prior={o for p in self.course.trajectory["A2"][:3] for o in p["outcomes"]}
        validate_step(self.course,"A2",lesson,step,set(),normalize,prior_outcomes=prior)
        with self.assertRaisesRegex(ValueError,"earlier taught phase"):
            validate_step(self.course,"A2",lesson,step,set(),normalize,prior_outcomes=())
        with self.assertRaisesRegex(ValueError,"earlier taught phase"):
            validate_step(self.course,"A2",lesson,dict(step,review=False),set(),normalize,prior_outcomes=prior)
        ordinary=dict(step)
        ordinary.pop("review")
        with self.assertRaisesRegex(ValueError,"scoped course case"):
            validate_step(self.course,"A2",lesson,ordinary,set(),normalize,prior_outcomes=prior)

    def test_all_ten_skills_have_exposure_and_non_phonetic_application(self):
        links=self.course.guided_skills.bindings[self.plan.route_id]
        skills=self.course.guided_skills.skills
        scope=set(self.course.phase_outcomes("A2",self.plan.phase))
        rehearsal={"en.a2.phonology.02.o02"}
        for kind in ("exposure","application"):
            self.assertEqual({skills[sid].outcome for b in links.values() if b.evidence==kind
                              for v in b.variants.values() for sid in v},
                             scope if kind=="exposure" else scope-rehearsal)
        self.assertTrue(rehearsal<={skills[sid].outcome for b in links.values()
                                   if b.mode=="phonetic_rehearsal" and b.evidence=="exposure"
                                   for v in b.variants.values() for sid in v})
        self.assertFalse(any(b.mode=="phonetic_rehearsal" and b.evidence=="application"
                             for b in links.values()))

    def test_unseen_transfer_and_hidden_audio(self):
        known=set(self.plan.previous.known)
        all_cues=set()
        plan=self.plan
        while plan is not None:
            for _,s in plan.steps.values():
                all_cues.update(normalize(x) for x in [s.get("cue",""),*s.get("cues",[])] if x)
            plan=plan.previous
        for _,s in self.plan.steps.values():
            if s["kind"]=="model":
                known.add(normalize(s["cue"]))
            elif s["kind"]=="listen_choice":
                self.assertIn(normalize(s["cue"]),known)
                self.assertFalse(s["stimulus"])
        tasks=load_transfer(self.course,"A2")[self.plan.phase]
        self.assertEqual(len(tasks),8)
        self.assertEqual(sum(t["kind"]=="reading" for t in tasks),2)
        self.assertEqual(sum(t["kind"]=="listening" for t in tasks),3)
        self.assertEqual(sum(t["kind"]=="writing" for t in tasks),2)
        for t in tasks:
            self.assertIn(t["outcome"],self.course.phase_outcomes("A2",self.plan.phase))
            self.assertFalse({"audio","answer","criteria","feedback"}&set(public_task(t)))
            if t["kind"]=="listening":
                self.assertNotIn(normalize(t["audio"]),all_cues)
                self.assertFalse(public_task(t)["stimulus"])

class A2NaturalFlowTests(unittest.TestCase):
    def test_all_four_phases_and_separate_transfer(self):
        import tempfile
        from course_session import CourseSession
        from lesson_planner import select_guided_phase
        from guided_test_fixtures import complete_step_fixture,positive_judge,create_ui_profile
        from guided_transfer import GuidedTransfer
        from ui_catalog import public_dashboard
        from test_a2_stories import A2_RESPONSES
        from test_a2_services import RESPONSES as SERVICES
        from test_a2_problems import RESPONSES as PROBLEMS
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"natural.sqlite"
            session=CourseSession(db,ROOT,allow_draft=True)
            profile=create_ui_profile(session)
            with self.assertRaisesRegex(ValueError,"prerequisite"):
                session.guided_planner(profile,"A2","a2.phase.04").next()
            total_turns=0
            for phase,responses,expected in (("a2.phase.01",A2_RESPONSES,62),
                                             ("a2.phase.02",SERVICES,63),
                                             ("a2.phase.03",PROBLEMS,67),
                                             ("a2.phase.04",RESPONSES,49)):
                self.assertEqual(select_guided_phase(session.practice,profile,"A2"),phase)
                plan=session.guided_planner(profile,"A2",phase)
                transfer=GuidedTransfer(plan)
                self.assertFalse(transfer.pending())
                seen=set()
                while True:
                    action=plan.next()
                    if action["action"]=="guided_route_complete":
                        break
                    step=action["step"]
                    self.assertNotIn(step["id"],seen)
                    seen.add(step["id"])
                    if step["kind"]=="conversation":
                        turns=[]
                        for cue,answer in zip(step["cues"],responses[step["id"]]):
                            turns.extend(({"role":"interlocutor","text":cue},
                                          {"role":"learner","text":answer,"confirmed":True}))
                        result=plan.observe_conversation(step["id"],turns=turns,
                                     evaluate=positive_judge,transcript_reviewed=True,queue_reply=True)
                        self.assertTrue(result["accepted"],step["id"])
                        self.assertEqual(result["acoustic_status"],"not_assessed")
                        total_turns+=len(responses[step["id"]])
                        if step["closing"]:
                            self.assertEqual(plan.pending_reply()["text"],step["closing"])
                            plan.acknowledge_reply(step["id"])
                    else:
                        complete_step_fixture(self,plan,step)
                self.assertEqual(len(seen),expected)
                self.assertEqual(plan.completed(),seen)
                self.assertTrue(transfer.pending())
                first=transfer.offer()
                self.assertTrue(transfer.presented(first["id"]))
                self.assertEqual(transfer.resolve(first["id"],answer=first["answer"])["status"],"demonstrated")
                self.assertTrue(transfer.skip_all())
                snapshot=transfer.snapshot()
                session=CourseSession(db,ROOT,allow_draft=True)
                self.assertEqual(GuidedTransfer(session.guided_planner(profile,"A2",phase)).snapshot(),snapshot)
            self.assertEqual(total_turns,153)
            dashboard=public_dashboard(db,ROOT,level="A2")
            self.assertEqual(dashboard["totals"]["completed_steps"],241)
            self.assertEqual(dashboard["totals"]["completed_lessons"],71)
            self.assertEqual(dashboard["mastery_status"],"not_validated")
            self.assertEqual(len(dashboard["current"]["topics"]),9)
            self.assertEqual(public_dashboard(db,ROOT,level="A1")["totals"]["completed_steps"],0)
            self.assertEqual(session.practice.history(profile),[])
