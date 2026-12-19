"""Phase-three scope and route compatibility; no live learner/acoustic validation."""
import hashlib
import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse
from lesson_planner import LessonPlan,normalize,route_registry
from guided_presentation import load_presentation,load_step_presentation
from guided_transfer import load_transfer,public_task

RESPONSES={
    "a2_home_issue.03": [
        "The kitchen tap is leaking.",
        "It started this morning.",
        "Could someone come after six?"
    ],
    "a2_obligation.03": [
        "You have to wear closed shoes.",
        "You mustn't bring food.",
        "You don't have to bring your own tools."
    ],
    "a2_advice.03": [
        "You should check your email.",
        "You could ask a classmate for a copy.",
        "You should save a backup."
    ],
    "a2_indefinite.03": [
        "Someone left a bag here.",
        "No, I didn't find anything with a name.",
        "We could ask everyone in the class."
    ],
    "a2_relative.03": [
        "I need a device that charges my phone.",
        "I need someone who repairs computers.",
        "What does faulty mean?"
    ],
    "a2_phrasal_words.03": [
        "It won't turn on.",
        "No, I'll plug it in now.",
        "I can pick it up tomorrow."
    ],
    "a2_separable.03": [
        "Turn it off.",
        "Plug it in.",
        "Let's look for them."
    ],
    "a2_return_goods.03": [
        "I'd like to return this charger. It doesn't work.",
        "Yes, here's the receipt.",
        "I'd prefer an exchange, but a refund is fine too."
    ],
    "a2_politeness.03": [
        "Could you help me with this machine, please? It isn't working.",
        "I'm going to the city centre.",
        "Could you show me how to buy it online?"
    ],
    "a2_relay.03": [
        "First, turn it off.",
        "Unplug the cable and wait for two minutes.",
        "No, you don't have to remove the battery."
    ],
    "a2_repair_words.03": [
        "Sorry, what does receipt mean?",
        "I need something that connects my phone to the charger.",
        "Yes, that's what I mean."
    ],
    "a2_problem_speak.03": [
        "My laptop won't turn on. It stopped working last night.",
        "No, I don't have another charger.",
        "I need it for class tomorrow morning. Could you check it today or suggest another option?"
    ],
    "a2_health_tech.03": [
        "My laptop won't turn on, so I can't upload the assignment.",
        "It's due at six this evening.",
        "Could I send a copy from my phone?"
    ],
    "a2_verb_patterns.03": [
        "I enjoy studying in the library.",
        "I've decided to finish my assignment today.",
        "I hope to ask a friend to check it."
    ],
    "a2_object_reflexive.03": [
        "My friend helped me.",
        "No, I fixed it myself.",
        "I sent him a message to say thank you."
    ],
    "a2_indirect_object.03": [
        "Could you send me the receipt?",
        "Yes, please send it to me by email.",
        "Yes, could you send my friend a copy as well?"
    ],
    "a2_manner.03": [
        "Could you speak more slowly, please?",
        "Open it carefully.",
        "Close it firmly."
    ],
    "a2_speech_acts.03": [
        "Of course, here it is.",
        "Okay, I'll leave my food outside.",
        "Thanks, I'll just show it on my phone next time."
    ]
}

class A2ProblemsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        cls.plan=LessonPlan(cls.course,"A2","a2.phase.03")

    def test_hash_chain_keeps_legacy_a0_and_declared_a1_a2(self):
        registry=route_registry(self.course)
        for level,phase,sep in (("A0","a0.phase.03",bytes((92,48))),
                                ("A1","a1.phase.02",bytes(1)),
                                ("A2","a2.phase.02",bytes(1)),
                                ("A2","a2.phase.03",bytes(1))):
            plan=LessonPlan(self.course,level,phase)
            raw=(ROOT/"authoring"/"lessons"/registry[level,phase]["path"]).read_bytes()
            self.assertEqual(plan.base_digest,hashlib.sha256(plan.previous.digest.encode("ascii")+sep+raw).hexdigest())

    def test_scope_and_components(self):
        plan=self.plan
        self.assertEqual(plan.previous.phase,"a2.phase.02")
        self.assertEqual(len(plan.lessons),22)
        self.assertEqual(len(plan.steps),67)
        self.assertEqual({o for l in plan.lessons for o in l["outcomes"]},
                         set(self.course.phase_outcomes("A2",plan.phase)))
        bindings=self.course.guided_skills.bindings[plan.route_id]
        conversations=self.course.guided_skills.conversations[plan.route_id]
        self.assertEqual(set(bindings)|set(conversations),set(plan.steps))
        self.assertFalse(set(bindings)&set(conversations))
        self.assertEqual(len(conversations),18)
        self.assertEqual(set(RESPONSES),set(conversations))
        for sid,c in conversations.items():
            step=plan.steps[sid][1]
            self.assertEqual(len(RESPONSES[sid]),len(step["cues"]))
            self.assertEqual(len(c.components),len(step["cues"]))
            self.assertTrue(step["role_context"])
        self.assertEqual(set(load_presentation(ROOT)[plan.route_id]),{l["id"] for l in plan.lessons})
        self.assertTrue(set(plan.steps)<=set(load_step_presentation(ROOT)))

    def test_novel_transfer_separate_from_rehearsal(self):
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

    def test_writing_requires_verifiable_evidence(self):
        from guided_transfer import grade_writing
        task=load_transfer(self.course,"A2")[self.plan.phase][3]
        self.assertEqual(grade_writing(task,"Hello",lambda *_:"{}")["status"],"unavailable")
        self.assertEqual(grade_writing(task,"Hello",lambda *_:None)["status"],"unavailable")

class A2ProblemsFlowTests(unittest.TestCase):
    def test_three_phase_prerequisites_and_separate_transfer(self):
        import tempfile
        from course_session import CourseSession
        from lesson_planner import select_guided_phase
        from guided_test_fixtures import complete_step_fixture,positive_judge
        from guided_transfer import GuidedTransfer
        from ui_catalog import public_dashboard,DEFAULT_PROFILE
        from test_a2_stories import A2_RESPONSES
        from test_a2_services import RESPONSES as SERVICES
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"problems.sqlite"
            public_dashboard(db,ROOT)
            session=CourseSession(db,ROOT,allow_draft=True)
            with self.assertRaisesRegex(ValueError,"prerequisite"):
                session.guided_planner(DEFAULT_PROFILE,"A2","a2.phase.03").next()
            total_turns=0
            for phase,responses,expected in (("a2.phase.01",A2_RESPONSES,62),
                                             ("a2.phase.02",SERVICES,63),
                                             ("a2.phase.03",RESPONSES,67)):
                self.assertEqual(select_guided_phase(session.practice,DEFAULT_PROFILE,"A2"),phase)
                plan=session.guided_planner(DEFAULT_PROFILE,"A2",phase)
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
                self.assertEqual(GuidedTransfer(session.guided_planner(DEFAULT_PROFILE,"A2",phase)).snapshot(),snapshot)
            self.assertEqual(total_turns,129)
            dashboard=public_dashboard(db,ROOT,level="A2")
            self.assertEqual(dashboard["totals"]["completed_steps"],192)
            self.assertEqual(dashboard["totals"]["completed_lessons"],59)
            self.assertEqual(dashboard["mastery_status"],"not_validated")
            self.assertEqual(public_dashboard(db,ROOT,level="A1")["totals"]["completed_steps"],0)
            self.assertEqual(session.practice.history(DEFAULT_PROFILE),[])
