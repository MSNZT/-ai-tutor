"""B1 phase three: argumentation, source mediation and prior speech review."""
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
    "b1_passive.03": [
        "The exhibits are checked every morning.",
        "It was opened in May.",
        "New signs were installed.",
        "Visitors can find their way around more easily."
    ],
    "b1_reported_statements.03": [
        "She said she was working from home today.",
        "She said she would send it by four today.",
        "No, she didn't say that."
    ],
    "b1_reported_questions.04": [
        "They asked if I was coming on Friday.",
        "They asked what time I could arrive.",
        "They asked me to bring my ID."
    ],
    "b1_indirect_questions.03": [
        "Could you tell me when the exhibition closes?",
        "Do you know if tickets are still available for today?",
        "Could you tell me how much a student ticket costs?"
    ],
    "b1_question_tags.04": [
        "We're going on Friday, aren't we?",
        "You haven't bought your ticket yet, have you?",
        "Great! Where shall we meet?"
    ],
    "b1_relative_clauses.03": [
        "I'd recommend the gallery that is next to the river.",
        "The museum, which is near the station, has recently been updated.",
        "It's easy to reach, and we could learn more about the city."
    ],
    "b1_concession.03": [
        "Although it was expensive, I found it useful.",
        "Yes, but despite finishing late, I kept attending.",
        "Yes, if someone can afford it, because the feedback was helpful."
    ],
    "b1_linking_arguments.03": [
        "I see your point because it could save time. However, people need training first.",
        "Then we could start with a small group and share what we learn.",
        "It would reduce the risk of mistakes, so the rest of the team could continue working."
    ],
    "b1_technology_words.03": [
        "I'd recommend a vocabulary app with short review sessions.",
        "The interface is clear, and it's easy to find previous lessons.",
        "They should check their privacy settings and back up important notes."
    ],
    "b1_environment_words.03": [
        "We could encourage people to bring reusable cups.",
        "It could reduce the number of disposable cups we throw away.",
        "We could have a few clean reusable cups available at the centre."
    ],
    "b1_culture_words.03": [
        "I'd like to visit the exhibition about local history.",
        "It helps us understand the town's cultural heritage.",
        "We could visit the main part of the exhibition and come back another day."
    ],
    "b1_word_partners.04": [
        "We should agree on the programme and choose a place.",
        "I could be responsible for contacting the participants.",
        "We can keep a record of what we've done and meet again on Friday."
    ],
    "b1_near_synonyms.04": [
        "Yes, I had to learn how to use a spreadsheet program.",
        "A colleague taught me the basics, and I practised on my own.",
        "I'd tell them to practise little and often."
    ],
    "b1_near_synonyms_more.04": [
        "They rose last month.",
        "I hope there will be, but I don't expect one yet.",
        "We could choose a free event instead."
    ],
    "b1_listen_gist.04": [
        "The cafe helps people repair useful things instead of throwing them away.",
        "Do volunteers teach visitors how to fix things themselves?"
    ],
    "b1_listen_opinion.04": [
        "Not completely. They like it but are concerned about the cost.",
        "I'd agree to a small trial and review the results later."
    ],
    "b1_fact_opinion.03": [
        "It says the centre opened in May.",
        "No, it says some visitors found it confusing.",
        "I'd ask how many visitors reported that problem."
    ],
    "b1_reading_arguments.04": [
        "Some people can't get to the centre after work.",
        "Online discussion may be less natural.",
        "Yes, I would try one online class because it could help people who can't travel."
    ],
    "b1_reading_inference.03": [
        "She seems to be interested in attending on another date.",
        "She asked about another date and had been looking forward to it.",
        "No, the text doesn't say whether the organiser replied."
    ],
    "b1_context_clues.04": [
        "It probably means there isn't enough water.",
        "The next sentence says there wasn't enough for everyone."
    ],
    "b1_relay_summary.03": [
        "Meet at the side entrance at a quarter to ten on Saturday.",
        "Bring a reusable water bottle. They'll provide gloves.",
        "Message the organiser by Friday evening.",
        "It finishes at noon."
    ],
    "b1_faithful_summary.03": [
        "Twenty tried it, and twelve said it was easier to use.",
        "No, the organisers think it may have, but they haven't measured them.",
        "We should measure waiting times and get more feedback."
    ],
    "b1_argument_exchange.03": [
        "Eighteen out of thirty learners preferred evening classes.",
        "No, weekend classes weren't tested.",
        "I'd offer one evening class and try a weekend class, so more people could attend.",
        "Then let's use one evening slot and ask whether a weekend teacher is available.",
        "It might be, so we could start with just one trial session and collect feedback.",
        "Let's check teacher availability and ask learners about a weekend session before booking anything."
    ]
}

class B1ArgumentsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        cls.plan=LessonPlan(cls.course,"B1","b1.phase.03")

    def test_exact_scope_and_review_contract(self):
        plan=self.plan
        self.assertEqual(plan.previous.phase,"b1.phase.02")
        self.assertEqual(len(plan.lessons),24)
        self.assertEqual(len(plan.steps),81)
        scope=set(self.course.phase_outcomes("B1",plan.phase))
        self.assertEqual({o for l in plan.lessons for o in l["outcomes"]},scope)
        links=self.course.guided_skills.bindings[plan.route_id]
        conversations=self.course.guided_skills.conversations[plan.route_id]
        self.assertEqual(set(links)|set(conversations),set(plan.steps))
        self.assertFalse(set(links)&set(conversations))
        self.assertEqual(set(conversations),set(RESPONSES))
        self.assertEqual(len(conversations),23)
        skills=self.course.guided_skills.skills
        for evidence in ("exposure","application"):
            self.assertEqual({skills[sid].outcome for b in links.values()
                              if b.evidence==evidence for v in b.variants.values()
                              for sid in v},scope)
        prior={o for p in self.course.trajectory["B1"][:2] for o in p["outcomes"]}
        for sid,c in conversations.items():
            lesson,step=plan.steps[sid]
            self.assertTrue(step["review"])
            self.assertIn(self.course.targets[step["target"]]["outcome_id"],prior)
            self.assertEqual(len(c.components),len(step["cues"]))
            self.assertEqual(len(RESPONSES[sid]),len(step["cues"]))
            validate_step(self.course,"B1",lesson,step,set(),normalize,prior_outcomes=prior)
            with self.assertRaises(ValueError):
                validate_step(self.course,"B1",lesson,step,set(),normalize,prior_outcomes=())
        self.assertEqual(sum(len(x) for x in RESPONSES.values()),71)

    def test_transfer_is_new_and_private_keys_are_not_public(self):
        tasks=load_transfer(self.course,"B1")[self.plan.phase]
        cues={normalize(c) for plan in (self.plan.previous.previous,self.plan.previous,self.plan)
              for _,s in plan.steps.values()
              for c in [s.get("cue",""),*s.get("cues",[])] if c}
        self.assertEqual(len(tasks),9)
        self.assertEqual(sum(t["kind"]=="reading" for t in tasks),2)
        self.assertEqual(sum(t["kind"]=="listening" for t in tasks),2)
        self.assertEqual(sum(t["kind"]=="writing" for t in tasks),4)
        self.assertEqual({t["outcome"] for t in tasks},
                         {"en.b1.listening.01.o01","en.b1.listening.02.o02",
                          "en.b1.writing.01.o03","en.b1.pragmatics.02.o01","en.b1.pragmatics.02.o02",
                          "en.b1.reading.02.o02"})
        for t in tasks:
            self.assertFalse({"audio","answer","criteria","feedback"}&set(public_task(t)))
            if t["kind"]=="listening":
                self.assertNotIn(normalize(t["audio"]),cues)
                self.assertFalse(public_task(t)["stimulus"])

    def test_three_phase_flow_no_mastery_award(self):
        import tempfile
        from course_session import CourseSession
        from guided_test_fixtures import complete_step_fixture,positive_judge
        from guided_transfer import GuidedTransfer
        from ui_catalog import DEFAULT_PROFILE,public_dashboard
        from test_b1_experience import RESPONSES as FIRST
        from test_b1_solutions import RESPONSES as SECOND
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"b1.sqlite"
            public_dashboard(db,ROOT)
            session=CourseSession(db,ROOT,allow_draft=True)
            with self.assertRaisesRegex(ValueError,"prerequisite"):
                session.guided_planner(DEFAULT_PROFILE,"B1","b1.phase.03").next()
            for phase,responses,expected in (("b1.phase.01",FIRST,56),("b1.phase.02",SECOND,64),
                                             ("b1.phase.03",RESPONSES,81)):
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
                self.assertTrue(transfer.skip_all())
            self.assertEqual(session.practice.history(DEFAULT_PROFILE),[])
            dashboard=public_dashboard(db,ROOT,level="B1")
            self.assertEqual(dashboard["totals"]["completed_steps"],201)
            self.assertEqual(dashboard["totals"]["completed_lessons"],59)
            self.assertEqual(dashboard["mastery_status"],"not_validated")
            self.assertEqual(len(dashboard["current"]["topics"]),13)
