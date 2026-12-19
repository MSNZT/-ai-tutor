"""Phase-two A2 route contracts; no learner or acoustic validation."""
import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse
from lesson_planner import LessonPlan,normalize
from guided_presentation import load_presentation,load_step_presentation

RESPONSES={
    "a2_hotel_words.04": [
        "I'd like to book a room for two from Friday to Sunday.",
        "A twin room, please. We need separate beds.",
        "What time is check-in, and how much is the room?"
    ],
    "a2_airport_words.03": [
        "I'm flying to London.",
        "Yes, one suitcase. I also have a carry-on bag.",
        "An aisle seat, please. Which gate should I go to?"
    ],
    "a2_trip_words.03": [
        "I'd like a ticket to Oxford, please.",
        "A return ticket, please. I'm going on Friday and coming back on Sunday.",
        "Which train gets to Oxford before noon?"
    ],
    "a2_zero_condition.03": [
        "If guests lose their key card, they ask at reception.",
        "If guests want breakfast, they order it the day before."
    ],
    "a2_permission.03": [
        "Could I leave my luggage here until check-in?",
        "Can I use the Wi-Fi while I wait?"
    ],
    "a2_able.03": [
        "Yes, I was able to change it yesterday.",
        "I won't be able to meet at two, but I'll be able to meet after three."
    ],
    "a2_too_enough.03": [
        "It's too expensive. We don't have enough money.",
        "Yes, it's big enough for us and within our budget."
    ],
    "a2_few_little.03": [
        "Yes, there are a few tickets left.",
        "No, we have little time left. Let's go to the platform."
    ],
    "a2_all_each.03": [
        "Yes, each guest needs a key card.",
        "Yes, all rooms have Wi-Fi.",
        "No, none of the rooms are available tonight."
    ],
    "a2_clarify_needs.03": [
        "Of course. What dates do you need?",
        "How many people are travelling, and what's your budget?",
        "I'll look for a room for two under seventy euros a night. Do you need separate beds?"
    ],
    "a2_booking_call.01": [
        "I'd like to book a room for two from Friday to Sunday.",
        "How much is it per night?",
        "What time can we check in?",
        "Can we cancel the booking for free?",
        "Yes, that works for us. I'd like to book it, please."
    ],
    "a2_negotiate_trip.02": [
        "Let's take the bus. It's cheaper.",
        "How about leaving at twelve? We'll get there at twelve forty.",
        "Great, let's take the bus at twelve."
    ],
    "a2_service_final.01": [
        "I've booked a room from Friday to Sunday, but my flight has been moved. I'll arrive on Saturday.",
        "Will there be an extra charge, or can I get a refund for Friday night?",
        "I understand. There's no extra charge, but I can't get a refund for Friday. That's fine."
    ],
    "a2_service_final.02": [
        "No, I'll arrive at four, so I won't be able to meet at three.",
        "Let's go on Sunday instead, so we'll have more time.",
        "How about eleven on Sunday?"
    ],
    "a2_first_condition.04": [
        "If it rains, we'll take a taxi.",
        "If the tickets are too expensive, we'll go to the free exhibition."
    ]
}

class A2ServicesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        cls.plan=LessonPlan(cls.course,"A2","a2.phase.02")

    def test_scoped_curriculum_and_components(self):
        plan=self.plan
        self.assertEqual(plan.previous.phase,"a2.phase.01")
        self.assertEqual(len(plan.lessons),19)
        self.assertEqual(len(plan.steps),63)
        self.assertEqual({o for l in plan.lessons for o in l["outcomes"]},
                         set(self.course.phase_outcomes("A2",plan.phase)))
        bindings=self.course.guided_skills.bindings[plan.route_id]
        conversations=self.course.guided_skills.conversations[plan.route_id]
        self.assertEqual(set(bindings)|set(conversations),set(plan.steps))
        self.assertFalse(set(bindings)&set(conversations))
        self.assertEqual(len(conversations),15)
        self.assertEqual(sum(len(c.components) for c in conversations.values()),41)
        for sid,c in conversations.items():
            step=plan.steps[sid][1]
            self.assertEqual(len(c.components),len(step["cues"]))
            self.assertEqual(len(RESPONSES[sid]),len(step["cues"]))
            self.assertTrue(step["role_context"])
        self.assertEqual(set(load_presentation(ROOT)[plan.route_id]),{l["id"] for l in plan.lessons})
        self.assertTrue(set(plan.steps)<=set(load_step_presentation(ROOT)))

    def test_listening_rehearsal_not_unseen_evidence(self):
        known=set(self.plan.previous.known)
        listening=0
        for _,step in self.plan.steps.values():
            if step["kind"]=="model":
                known.add(normalize(step["cue"]))
            elif step["kind"]=="listen_choice":
                self.assertIn(normalize(step["cue"]),known)
                self.assertFalse(step["stimulus"])
                listening+=1
        self.assertEqual(listening,8)


    def test_transfer_is_new_and_scoped(self):
        from guided_transfer import load_transfer,public_task
        tasks=load_transfer(self.course,"A2")[self.plan.phase]
        self.assertEqual(len(tasks),6)
        self.assertEqual(sum(t["kind"]=="listening" for t in tasks),3)
        self.assertEqual(sum(t["kind"]=="writing" for t in tasks),2)
        known={normalize(c) for plan in (self.plan.previous,self.plan)
               for _,s in plan.steps.values()
               for c in [s.get("cue",""),*s.get("cues",[])] if c}
        for t in tasks:
            self.assertIn(t["outcome"],self.course.phase_outcomes("A2",self.plan.phase))
            public=public_task(t)
            self.assertFalse({"audio","answer","criteria","feedback"}&set(public))
            if t["kind"]=="listening":
                self.assertNotIn(normalize(t["audio"]),known)
                self.assertFalse(public["stimulus"])

    def test_fixed_dialogue_accepts_different_feasible_choices(self):
        negotiation=self.plan.steps["a2_negotiate_trip.02"][1]
        self.assertNotIn("Twelve works",negotiation["cues"][-1])
        self.assertNotIn("Sunday is fine",self.plan.steps["a2_service_final.02"][1]["cues"][-1])
        self.assertIn("seventy euros",self.plan.steps["a2_hotel_words.04"][1]["closing"])


    def test_booking_review_requires_learner_evidence(self):
        import json
        from guided_transfer import load_transfer,grade_writing
        task=load_transfer(self.course,"A2")[self.plan.phase][3]
        answer=("Hello, I would like a twin room for two from June 12 to 14. "
                "What is the nightly rate? Can we arrive at 9 pm, "
                "and is cancellation free? Many thanks.")
        quotes={"request":"a twin room for two from June 12 to 14",
                "price":"What is the nightly rate?",
                "arrival":"Can we arrive at 9 pm, and is cancellation free?",
                "tone":"Many thanks."}
        def judge(system,user,schema):
            self.assertEqual(json.loads(user)["level"],"A2")
            self.assertEqual(set(schema["required"]),set(quotes))
            return json.dumps({k:{"status":"demonstrated","evidence":q}
                               for k,q in quotes.items()})
        self.assertEqual(grade_writing(task,answer,judge)["status"],"demonstrated")
        self.assertEqual(grade_writing(task,"Hello",judge)["status"],"unavailable")
        self.assertEqual(grade_writing(task,answer,lambda *_:"{}")["status"],"unavailable")

class A2ServicesFlowTests(unittest.TestCase):
    def test_two_phases_and_separate_optional_transfer(self):
        import tempfile
        from course_session import CourseSession
        from lesson_planner import select_guided_phase
        from guided_test_fixtures import complete_step_fixture,positive_judge
        from guided_transfer import GuidedTransfer
        from ui_catalog import public_dashboard,DEFAULT_PROFILE
        from test_a2_stories import A2_RESPONSES
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"services.sqlite"
            public_dashboard(db,ROOT)
            session=CourseSession(db,ROOT,allow_draft=True)
            self.assertEqual(select_guided_phase(session.practice,DEFAULT_PROFILE,"A2"),"a2.phase.01")
            with self.assertRaisesRegex(ValueError,"prerequisite"):
                session.guided_planner(DEFAULT_PROFILE,"A2","a2.phase.02").next()
            total_turns=0
            closures=0
            snapshots=[]
            for phase,responses,expected in (("a2.phase.01",A2_RESPONSES,62),
                                             ("a2.phase.02",RESPONSES,63)):
                planner=session.guided_planner(DEFAULT_PROFILE,"A2",phase)
                transfer=GuidedTransfer(planner)
                self.assertFalse(transfer.pending())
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
                        for cue,answer in zip(step["cues"],responses[step["id"]]):
                            turns.extend(({"role":"interlocutor","text":cue},
                                          {"role":"learner","text":answer,"confirmed":True}))
                        result=planner.observe_conversation(step["id"],turns=turns,
                                     evaluate=positive_judge,transcript_reviewed=True,queue_reply=True)
                        self.assertTrue(result["accepted"],step["id"])
                        self.assertEqual(result["acoustic_status"],"not_assessed")
                        total_turns+=len(responses[step["id"]])
                        if step["closing"]:
                            self.assertEqual(planner.pending_reply()["text"],step["closing"])
                            planner.acknowledge_reply(step["id"])
                            closures+=1
                    else:
                        complete_step_fixture(self,planner,step)
                self.assertEqual(len(seen),expected)
                self.assertEqual(planner.completed(),seen)
                self.assertTrue(transfer.pending())
                first=transfer.offer()
                self.assertEqual(first["kind"],"listening")
                self.assertTrue(transfer.presented(first["id"]))
                self.assertEqual(transfer.resolve(first["id"],answer=first["answer"])["status"],"demonstrated")
                self.assertTrue(transfer.skip_all())
                self.assertFalse(transfer.pending())
                snapshots.append(transfer.snapshot())
                session=CourseSession(db,ROOT,allow_draft=True)
            self.assertEqual(total_turns,75)
            self.assertEqual(closures,5)
            self.assertEqual(GuidedTransfer(session.guided_planner(DEFAULT_PROFILE,"A2","a2.phase.01")).snapshot(),snapshots[0])
            self.assertEqual(GuidedTransfer(session.guided_planner(DEFAULT_PROFILE,"A2","a2.phase.02")).snapshot(),snapshots[1])
            self.assertEqual(session.practice.history(DEFAULT_PROFILE),[])
            dashboard=public_dashboard(db,ROOT,level="A2")
            self.assertEqual(dashboard["totals"]["completed_steps"],125)
            self.assertEqual(dashboard["totals"]["completed_lessons"],37)
            self.assertEqual(dashboard["mastery_status"],"not_validated")
            self.assertEqual(public_dashboard(db,ROOT,level="A1")["totals"]["completed_steps"],0)
