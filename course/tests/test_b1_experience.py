"""B1 phase one: exact authored scope and formative route contract."""
import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse
from lesson_planner import LessonPlan,normalize
from guided_transfer import load_transfer,public_task
from guided_presentation import load_presentation,load_step_presentation

RESPONSES={
    "b1_perfect_process.04": [
        "I've been learning English in the evenings.",
        "I've been studying for six months.",
        "I can understand more now, but speaking is still hard.",
        "I'd suggest practising every day. What language would you like to learn?"
    ],
    "b1_perfect_result.03": [
        "I've been working on the presentation all week.",
        "I've written the introduction and found two sources.",
        "I've been checking the data, and it's taking a long time.",
        "Could you check my slides? Have you finished your part?"
    ],
    "b1_past_perfect.04": [
        "Last Friday I arrived at a meeting an hour late.",
        "I'd written down the wrong time.",
        "I called my colleague and explained the mistake.",
        "Luckily, we arranged another meeting the next day."
    ],
    "b1_narrative_tenses.03": [
        "I was walking to work when it started raining heavily.",
        "I ran into a cafe and waited there.",
        "I'd forgotten my umbrella because I had left home in a hurry.",
        "I felt relieved when my colleague offered me a lift."
    ],
    "b1_future_continuous.03": [
        "I'm afraid I won't be free then.",
        "I'll be attending a class.",
        "Half past four works for me. Shall we arrange it for then?",
        "Let's discuss the project deadline."
    ],
    "b1_tense_choice.04": [
        "Last month I joined a photography course.",
        "I'd bought a camera a few weeks earlier.",
        "I've been taking photos every weekend since then.",
        "I'm going to visit a photography exhibition next week."
    ],
    "b1_used_to_forms.03": [
        "Yes, I started an evening course.",
        "I used to spend my evenings at home.",
        "I'm used to studying after work now.",
        "It took a few weeks. What do you find difficult about your new office?"
    ],
    "b1_participial_adjectives.04": [
        "It was interesting, but the first lesson was confusing.",
        "I was worried about the final project.",
        "I was pleased with the teacher's feedback.",
        "What are you interested in learning?"
    ],
    "b1_work_words.03": [
        "I'd like to develop my skills and work on larger projects.",
        "I've been working on group projects for a year.",
        "I make a plan and ask for feedback if I'm unsure.",
        "How does the team organise its workload?"
    ],
    "b1_study_relationships.03": [
        "I try to ask questions and listen to other people.",
        "Yes, I took part in a project last year.",
        "I learned that clear feedback and teamwork are important.",
        "Try joining a study group. Are there any activities after your lessons?"
    ],
    "b1_listening_sequence.04": [
        "The colleague had already called the client.",
        "It may have saved time because the client needed an answer.",
        "They probably discussed the call and planned the next steps."
    ],
    "b1_reading_story.04": [
        "She expected to learn about cameras.",
        "She didn't know how to use her camera properly.",
        "A classmate helped her with the settings.",
        "I think practice and support can help us learn something new."
    ],
    "b1_followup.03": [
        "Really? What made you change jobs?",
        "That makes sense. What do you like about a smaller team?",
        "That sounds difficult. What helped you get used to it?",
        "That's great. How did your colleague help you?"
    ],
    "b1_connected_speech.04": [
        "I decided to study in the morning because I'm more focused then. I used to work late and often felt tired.",
        "For example, yesterday I finished my assignment before lunch and had more free time.",
        "Yes, because it helps me stay organised, although getting up early is still difficult."
    ],
    "b1_conversation_club.03": [
        "That sounds useful. I've been looking for more speaking practice.",
        "We could meet at the public library if there's a free room. Do you know whether it's possible?",
        "How about Thursday evening?",
        "We could start in pairs and let people choose an easy topic.",
        "Let's introduce ourselves and discuss a short article.",
        "Yes, let's check the library first and meet on Thursday if it's available."
    ],
    "b1_conversation_club.04": [
        "That sounds interesting. What kind of work do you do there?",
        "How do you help people get to know each other?"
    ]
}

class B1ExperienceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        cls.plan=LessonPlan(cls.course,"B1","b1.phase.01")

    def test_exact_scope_and_skill_contract(self):
        plan=self.plan
        self.assertIsNone(plan.previous)
        self.assertEqual(plan.next_phase["id"],"b1.phase.02")
        self.assertEqual(len(plan.lessons),16)
        self.assertEqual(len(plan.steps),56)
        scope=set(self.course.phase_outcomes("B1",plan.phase))
        self.assertEqual({o for l in plan.lessons for o in l["outcomes"]},scope)
        links=self.course.guided_skills.bindings[plan.route_id]
        conversations=self.course.guided_skills.conversations[plan.route_id]
        self.assertEqual(set(links)|set(conversations),set(plan.steps))
        self.assertFalse(set(links)&set(conversations))
        self.assertEqual(set(conversations),set(RESPONSES))
        self.assertEqual(len(conversations),16)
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
        rehearsal={"en.b1.phonology.02.o01"}
        self.assertEqual(applied,scope-rehearsal)
        self.assertTrue(rehearsal<={skills[sid].outcome for b in links.values()
                                   if b.mode=="phonetic_rehearsal" and b.evidence=="exposure"
                                   for v in b.variants.values() for sid in v})
        self.assertFalse(any(b.mode=="phonetic_rehearsal" and b.evidence=="application"
                             for b in links.values()))
        self.assertEqual(sum(len(x) for x in RESPONSES.values()),62)
        self.assertEqual(set(load_presentation(ROOT)[plan.route_id]),{l["id"] for l in plan.lessons})
        self.assertTrue(set(plan.steps)<=set(load_step_presentation(ROOT)))

    def test_transfer_is_new_and_private_keys_are_not_public(self):
        tasks=load_transfer(self.course,"B1")[self.plan.phase]
        cues={normalize(c) for _,s in self.plan.steps.values()
              for c in [s.get("cue",""),*s.get("cues",[])] if c}
        self.assertEqual(len(tasks),7)
        self.assertEqual(sum(t["kind"]=="reading" for t in tasks),2)
        self.assertEqual(sum(t["kind"]=="listening" for t in tasks),2)
        for t in tasks:
            self.assertFalse({"audio","answer","criteria","feedback"}&set(public_task(t)))
            if t["kind"]=="listening":
                self.assertNotIn(normalize(t["audio"]),cues)
                self.assertFalse(public_task(t)["stimulus"])

    def test_synthetic_flow_does_not_award_level(self):
        import tempfile
        from course_session import CourseSession
        from guided_test_fixtures import complete_step_fixture,positive_judge,create_ui_profile
        from guided_transfer import GuidedTransfer
        from ui_catalog import public_dashboard
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"b1.sqlite"
            session=CourseSession(db,ROOT,allow_draft=True)
            profile=create_ui_profile(session)
            a2=session.guided_planner(profile,"A2","a2.phase.01")
            before=a2.history_snapshot()
            planner=session.guided_planner(profile,"B1","b1.phase.01")
            transfer=GuidedTransfer(planner)
            self.assertFalse(transfer.pending())
            from free_talk import available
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
                    for cue,response in zip(step["cues"],RESPONSES[step["id"]]):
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
            self.assertEqual(len(seen),56)
            self.assertEqual(planner.completed(),seen)
            self.assertTrue(transfer.pending())
            self.assertTrue(transfer.skip_all())
            self.assertEqual(a2.history_snapshot(),before)
            self.assertEqual(session.practice.history(profile),[])
            dashboard=public_dashboard(db,ROOT,level="B1")
            self.assertEqual(dashboard["totals"]["completed_steps"],56)
            self.assertEqual(dashboard["totals"]["completed_lessons"],16)
            self.assertEqual(dashboard["mastery_status"],"not_validated")
            self.assertEqual({t["id"] for t in dashboard["current"]["topics"]},
                             {"b1_learning","b1_unexpected","b1_career","b1_group","b1_lexical_library"})
