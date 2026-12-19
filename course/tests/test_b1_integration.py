"""B1 final phase: register, prosody rehearsal, integration and transfer."""
import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse
from lesson_planner import LessonPlan,normalize
from guided_transfer import load_transfer,public_task
from guided_conversation import validate_step

RESPONSES={
    "b1_natural_reactions.03": [
        "I'm up for it. What kind of cafe is it?",
        "Fair enough. Good luck with your exam!",
        "Works for me. Shall we meet at three?",
        "Great, no rush. See you then!"
    ],
    "b1_casual_tone.03": [
        "I get it. Presenting can be stressful.",
        "That sounds frustrating. Would it help to practise together?",
        "No problem. You've got this."
    ],
    "b1_reductions_everyday.03": [
        "No problem. Do you know when you'll be free?",
        "Would seven thirty work for you?",
        "Great. See you at seven thirty."
    ],
    "b1_reductions_modals.03": [
        "That's frustrating. What did you do next?",
        "You might have saved time if you'd checked the route earlier.",
        "I'd check the timetable and leave a bit earlier."
    ],
    "b1_reductions_register.03": [
        "Do you mean the slides aren't ready yet?",
        "Sure, could you send them to me?",
        "Great, I'll check them as soon as I get them."
    ],
    "b1_neutral_register.03": [
        "Unfortunately, my colleague won't be able to attend at two.",
        "They asked whether we could postpone it until four.",
        "Not yet. I'll get back to them once we've checked everyone's availability."
    ],
    "b1_register_requests.03": [
        "Could you clarify when the new session will take place?",
        "Do I need to register again, or is my original booking still valid?",
        "Thank you for confirming. Could you send me the further details by email?"
    ],
    "b1_sentence_focus.05": [
        "No, I ordered tea, not coffee.",
        "Actually, I'd like lemon, not milk.",
        "Exactly, thanks."
    ],
    "b1_thought_groups.05": [
        "Although the train was late, I still needed to get to the meeting on time.",
        "I called a colleague, who arranged a lift for me.",
        "We arrived before the meeting started, so everything worked out."
    ],
    "b1_intonation_meaning.03": [
        "Six? Do you mean six in the evening?",
        "It does. Are we still meeting at the same place?",
        "Great, thanks for clarifying."
    ],
    "b1_turn_taking.03": [
        "Can I finish my point about accessibility first?",
        "Some people can't travel far, so the location matters too. What do you think?",
        "Shall we get back to comparing both price and location?",
        "Great. Could we start with the room near the station?"
    ],
    "b1_turn_taking.04": [
        "We haven't heard from Sam yet. Sam, what do you think?",
        "Thanks for saying that. How about a shorter meeting with a written update afterwards?",
        "Great. Let's check whether the others agree too."
    ],
    "b1_written_audio_update.03": [
        "Yes, it's on Thursday at eleven in Room Six.",
        "Could you tell me what time it finishes?",
        "Thanks. So I still need to register by Tuesday and bring a laptop, right?"
    ],
    "b1_integrated_decision.03": [
        "I'd prefer the museum if the weather is bad, but the park is cheaper.",
        "Twelve euros might be too much for some members, so we should ask the group.",
        "Then the museum fits your schedule better, or we could shorten the park visit.",
        "That sounds reasonable. Could we ask the group before booking?",
        "We still need to check availability. Let's do that before we confirm the visit.",
        "Yes. We'll check the tickets and ask about the budget before making a final decision."
    ]
}

class B1IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        cls.plan=LessonPlan(cls.course,"B1","b1.phase.04")

    def test_exact_scope_and_review_contract(self):
        plan=self.plan
        self.assertEqual(plan.previous.phase,"b1.phase.03")
        self.assertIsNone(plan.next_phase)
        self.assertEqual(len(plan.lessons),13)
        self.assertEqual(len(plan.steps),44)
        scope=set(self.course.phase_outcomes("B1",plan.phase))
        self.assertEqual({o for l in plan.lessons for o in l["outcomes"]},scope)
        links=self.course.guided_skills.bindings[plan.route_id]
        conversations=self.course.guided_skills.conversations[plan.route_id]
        self.assertEqual(set(links)|set(conversations),set(plan.steps))
        self.assertFalse(set(links)&set(conversations))
        self.assertEqual(set(conversations),set(RESPONSES))
        self.assertEqual(len(conversations),14)
        prior={o for p in self.course.trajectory["B1"][:3] for o in p["outcomes"]}
        for sid,c in conversations.items():
            lesson,step=plan.steps[sid]
            if step.get("review"):
                self.assertIn(self.course.targets[step["target"]]["outcome_id"],prior)
                with self.assertRaises(ValueError):
                    validate_step(self.course,"B1",lesson,step,set(),normalize,prior_outcomes=())
            else:
                self.assertIn(self.course.targets[step["target"]]["outcome_id"],scope)
            self.assertEqual(len(c.components),len(step["cues"]))
            self.assertEqual(len(RESPONSES[sid]),len(step["cues"]))
            validate_step(self.course,"B1",lesson,step,set(),normalize,prior_outcomes=prior)
        self.assertEqual(sum(len(x) for x in RESPONSES.values()),47)
        self.assertEqual({sid for sid,b in links.items() if b.mode=="phonetic_rehearsal"},
                         {"b1_sentence_focus.03","b1_sentence_focus.04",
                          "b1_thought_groups.03","b1_thought_groups.04"})

    def test_dual_source_is_visible_but_audio_and_keys_are_not(self):
        tasks=load_transfer(self.course,"B1")[self.plan.phase]
        self.assertEqual(len(tasks),6)
        listening=[t for t in tasks if t["kind"]=="listening"]
        self.assertEqual(len(listening),2)
        for t in listening:
            public=public_task(t)
            self.assertEqual(public["stimulus"],t["written_source"])
            self.assertNotIn(t["audio"],str(public))
            self.assertFalse({"audio","answer","criteria","feedback"}&set(public))
        for t in tasks:
            self.assertFalse({"audio","answer","criteria","feedback"}&set(public_task(t)))

    def test_loader_rejects_missing_or_misplaced_written_source(self):
        import json
        import tempfile
        from copy import deepcopy
        from types import SimpleNamespace
        original=load_transfer(self.course,"B1")
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            path=root/"authoring"/"lessons"/"b1_transfer.json"
            path.parent.mkdir(parents=True)
            course=SimpleNamespace(package=SimpleNamespace(root=root),
                trajectory=self.course.trajectory,phase_outcomes=self.course.phase_outcomes)
            def write(phases):
                path.write_text(json.dumps({"schema_version":1,"level":"B1","phases":phases},
                                          ensure_ascii=False),encoding="utf-8")
            write(original)
            self.assertEqual(load_transfer(course,"B1"),original)
            for problem in ("missing","same","wrong_scope","empty"):
                rows=deepcopy(original)
                target=rows["b1.phase.04"][0]
                if problem=="missing":
                    target.pop("written_source")
                elif problem=="same":
                    target["written_source"]=target["audio"]
                elif problem=="empty":
                    target["written_source"]=" "
                else:
                    rows["b1.phase.01"][0]["written_source"]="Email: an unrelated source."
                write(rows)
                with self.assertRaisesRegex(ValueError,"multimodal written source"):
                    load_transfer(course,"B1")

    def test_four_phase_flow_no_mastery_award(self):
        import tempfile
        from course_session import CourseSession
        from guided_test_fixtures import complete_step_fixture,positive_judge
        from guided_transfer import GuidedTransfer
        from ui_catalog import DEFAULT_PROFILE,public_dashboard
        from test_b1_experience import RESPONSES as FIRST
        from test_b1_solutions import RESPONSES as SECOND
        from test_b1_arguments import RESPONSES as THIRD
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"b1.sqlite"
            public_dashboard(db,ROOT)
            session=CourseSession(db,ROOT,allow_draft=True)
            for phase,responses,expected in (("b1.phase.01",FIRST,56),("b1.phase.02",SECOND,64),
                                             ("b1.phase.03",THIRD,81),("b1.phase.04",RESPONSES,44)):
                planner=session.guided_planner(DEFAULT_PROFILE,"B1",phase)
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
                if phase=="b1.phase.04":
                    task=transfer.offer()
                    self.assertTrue(transfer.presented(task["id"]))
                    self.assertEqual(transfer.resolve(task["id"],answer=task["answer"])["status"],"demonstrated")
                self.assertTrue(transfer.skip_all())
            self.assertEqual(session.practice.history(DEFAULT_PROFILE),[])
            dashboard=public_dashboard(db,ROOT,level="B1")
            self.assertEqual(dashboard["totals"]["completed_steps"],245)
            self.assertEqual(dashboard["totals"]["completed_lessons"],72)
            self.assertEqual(dashboard["mastery_status"],"not_validated")
            self.assertEqual(len(dashboard["current"]["topics"]),17)
