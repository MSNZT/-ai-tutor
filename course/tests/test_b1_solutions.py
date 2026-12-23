"""B1 phase two: exact scope and formative problem-solving practice."""
import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse
from lesson_planner import LessonPlan,normalize
from guided_transfer import load_transfer,public_task

RESPONSES={
    "b1_second_conditional.04": [
        "If I could choose, I'd have small classes and regular conversations.",
        "I'd choose it because everyone could speak more and get individual feedback.",
        "For example, students could practise a short discussion in pairs.",
        "We could meet online to keep the cost down."
    ],
    "b1_third_conditional.03": [
        "We started too late and missed the deadline.",
        "If we'd checked the date, we could have started sooner.",
        "We should agree on a deadline at the start and check progress each week.",
        "It would give us time to notice problems before the final day."
    ],
    "b1_deduction_now.04": [
        "My pass isn't opening the door, although I've booked a desk.",
        "It might be a problem with the system, but I'm not sure.",
        "Could you check the booking first? If it's correct, a temporary pass would help.",
        "Yes, thanks. Will it work until the end of the day?"
    ],
    "b1_deduction_past.03": [
        "It says the parcel was delivered yesterday, but I haven't received it.",
        "The driver might have left it at a different entrance.",
        "Yes, I've checked it. Could you contact the driver?",
        "Yes. Could you let me know by email?"
    ],
    "b1_gerund_infinitive_meaning.04": [
        "I was editing a document.",
        "Yes, I tried restarting it, but it still freezes.",
        "Yes, I remember saving it just before the app froze.",
        "We should remember to make a backup before changing anything."
    ],
    "b1_reflexive_reciprocal.03": [
        "I could prepare the written outline myself.",
        "We could check each other's work and share ideas.",
        "We could practise the presentation together before sending it."
    ],
    "b1_both_either_neither.03": [
        "Neither bus gets me there before noon.",
        "Yes, that would work. How much does it cost?",
        "Yes, please. Could you confirm the arrival time?"
    ],
    "b1_so_such.03": [
        "It was such a long meeting that people lost concentration.",
        "The room was so noisy that we couldn't hear everyone.",
        "I'd keep the meeting shorter and choose a quieter room."
    ],
    "b1_purpose.03": [
        "I'd travel the night before to avoid being late.",
        "I'd book in advance in order to get a cheaper ticket.",
        "To save time and make it easier to arrive before nine.",
        "We could stay near a direct bus route instead."
    ],
    "b1_travel_budget.03": [
        "I need to arrive before two tomorrow, and I'm trying to stick to a budget.",
        "I'd take the train because it's cheaper and arrives on time.",
        "Could you tell me when I'll know whether I can get a refund?",
        "Yes, please. Could you confirm the departure time too?"
    ],
    "b1_news_money.03": [
        "Yes, it says fares may rise next month, but it hasn't been confirmed.",
        "I'd check a reliable source and the transport company's website.",
        "We could book in advance if the price is reasonable."
    ],
    "b1_phrasal_syntax.04": [
        "Let's look into the delay and contact the supplier.",
        "We could put it off until we know when the materials will arrive.",
        "We'll need to work out an alternative plan.",
        "I'll check the order, and you could contact the supplier."
    ],
    "b1_phrasal_context.03": [
        "I've fallen behind because I missed several lessons.",
        "I'd like to review the notes and set up a short study session.",
        "Yes, we could work on Saturday and I'll study by myself before then."
    ],
    "b1_listen_details.04": [
        "It's been moved to Thursday.",
        "No, the time wasn't mentioned. Could you check it?",
        "Of course. I'll tell them it's on Thursday at ten in the main office."
    ],
    "b1_work_email.04": [
        "The presentation has moved from Friday to Thursday afternoon.",
        "By Wednesday at five.",
        "Not yet. We need the latest figures. Could you ask the finance team?",
        "I'll finish the other slides and add the figures when we get them."
    ],
    "b1_polite_disagreement.03": [
        "I see your point, but I have classes on some evenings.",
        "We could share a short update online every day.",
        "How about meeting in person twice a week and sharing updates in between?",
        "Yes, Tuesday and Thursday would work for me."
    ],
    "b1_clarify_repair.04": [
        "Sorry, I meant thirteen minutes, not thirty.",
        "No, the side entrance, next to the pharmacy.",
        "Exactly. I'll see you there in thirteen minutes."
    ],
    "b1_solution_dialogue.03": [
        "We need it by five on Monday because our event starts on Tuesday morning.",
        "Neither is ideal. Express delivery is over our budget and Tuesday is too late.",
        "That might work. Is it possible to collect it at two?",
        "Could we collect it at a quarter to three instead?",
        "Could you confirm the collection address and what documents we need?",
        "Yes, please. We'll collect it on Monday at a quarter to three."
    ]
}

class B1SolutionsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        cls.plan=LessonPlan(cls.course,"B1","b1.phase.02")

    def test_exact_scope_and_skill_contract(self):
        plan=self.plan
        self.assertEqual(plan.previous.phase,"b1.phase.01")
        self.assertEqual(len(plan.lessons),19)
        self.assertEqual(len(plan.steps),64)
        scope=set(self.course.phase_outcomes("B1",plan.phase))
        self.assertEqual({o for l in plan.lessons for o in l["outcomes"]},scope)
        links=self.course.guided_skills.bindings[plan.route_id]
        conversations=self.course.guided_skills.conversations[plan.route_id]
        self.assertEqual(set(links)|set(conversations),set(plan.steps))
        self.assertFalse(set(links)&set(conversations))
        self.assertEqual(set(conversations),set(RESPONSES))
        self.assertEqual(len(conversations),18)
        skills=self.course.guided_skills.skills
        exposed={skills[sid].outcome for b in links.values() if b.evidence=="exposure"
                 for v in b.variants.values() for sid in v}
        applied={skills[sid].outcome for b in links.values() if b.evidence=="application"
                 for v in b.variants.values() for sid in v}
        for sid,c in conversations.items():
            step=plan.steps[sid][1]
            self.assertEqual(len(c.components),len(step["cues"]))
            self.assertEqual(len(RESPONSES[sid]),len(step["cues"]))
            applied.add(self.course.targets[step["target"]]["outcome_id"])
        self.assertEqual(exposed,scope)
        rehearsal={"en.b1.phonology.02.o02"}
        self.assertEqual(applied,scope-rehearsal)
        self.assertTrue(rehearsal<={skills[sid].outcome for b in links.values()
                                   if b.mode=="phonetic_rehearsal" and b.evidence=="exposure"
                                   for v in b.variants.values() for sid in v})
        self.assertFalse(any(b.mode=="phonetic_rehearsal" and b.evidence=="application"
                             for b in links.values()))
        self.assertEqual(sum(len(x) for x in RESPONSES.values()),67)

    def test_transfer_is_new_and_private_keys_are_not_public(self):
        tasks=load_transfer(self.course,"B1")[self.plan.phase]
        cues={normalize(c) for plan in (self.plan.previous,self.plan)
              for _,s in plan.steps.values()
              for c in [s.get("cue",""),*s.get("cues",[])] if c}
        self.assertEqual(len(tasks),7)
        self.assertEqual(sum(t["kind"]=="reading" for t in tasks),2)
        self.assertEqual(sum(t["kind"]=="listening" for t in tasks),2)
        for t in tasks:
            self.assertFalse({"audio","answer","criteria","feedback"}&set(public_task(t)))
            if t["kind"]=="listening":
                self.assertNotIn(normalize(t["audio"]),cues)
                self.assertFalse(public_task(t)["stimulus"])

    def test_two_phase_flow_no_mastery_award(self):
        import tempfile
        from course_session import CourseSession
        from guided_test_fixtures import complete_step_fixture,positive_judge,create_ui_profile
        from guided_transfer import GuidedTransfer
        from ui_catalog import public_dashboard
        from test_b1_experience import RESPONSES as FIRST
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"b1.sqlite"
            session=CourseSession(db,ROOT,allow_draft=True)
            profile=create_ui_profile(session)
            with self.assertRaisesRegex(ValueError,"prerequisite"):
                session.guided_planner(profile,"B1","b1.phase.02").next()
            for phase,responses,expected in (("b1.phase.01",FIRST,56),("b1.phase.02",RESPONSES,64)):
                planner=session.guided_planner(profile,"B1",phase)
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
                        for cue,response in zip(step["cues"],responses[step["id"]]):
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
                self.assertEqual(len(seen),expected)
                self.assertEqual(planner.completed(),seen)
                self.assertTrue(transfer.pending())
                self.assertTrue(transfer.skip_all())
            self.assertEqual(session.practice.history(profile),[])
            dashboard=public_dashboard(db,ROOT,level="B1")
            self.assertEqual(dashboard["totals"]["completed_steps"],120)
            self.assertEqual(dashboard["totals"]["completed_lessons"],35)
            self.assertEqual(dashboard["mastery_status"],"not_validated")
            self.assertEqual(len(dashboard["current"]["topics"]),9)
