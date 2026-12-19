"""Synthetic full A1 route persistence test, not a learner or provider evaluation."""
import sys
import tempfile
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from course_session import CourseSession
from lesson_planner import select_guided_phase
from guided_test_fixtures import complete_step_fixture,positive_judge
from ui_catalog import public_dashboard,DEFAULT_PROFILE

RESPONSES={
    "a1_routine.03":["I make breakfast and read the news.","At seven."],
    "a1_third_person.04":["Sam works in an office.","He watches TV in the evening."],
    "a1_questions.04":["No, I don't.","Does your sister work at home?"],
    "a1_wh_questions.04":["I live in Berlin.","Where do you work?"],
    "a1_frequency.04":["I often read.","Yes, I'm usually tired in the evening."],
    "a1_family_home.04":["I've got a brother.","My home is small but nice."],
    "a1_ownership.04":["It's Mia's bag.","It's our room."],
    "a1_object_pronouns.04":["Yes, I know him.","I often talk to her."],
    "a1_possessive_pronouns.04":["Yes, it's mine.","No, it's hers."],
    "a1_work_study.04":["I'm a student.","I study at a university."],
    "a1_continuous.04":["I usually read in the evening.","I'm cooking dinner now."],
    "a1_describe_people.02":["I'm Alex, a student.","I live with my brother.","I usually read books in the evening."],
    "a1_shop_food.03":["I'm looking for cheese.","I need a jacket."],
    "a1_shop_some_any.04":["I have some rice.","Do you have any eggs?"],
    "a1_shop_quantities.04":["How many tomatoes do we need?","How much water do we need?"],
    "a1_shop_requests.03":["Can I try it on?","Could you help me, please?"],
    "a1_shop_preferences.04":["I like cooking because it's fun.","I'd like some soup.","What would you like?"],
    "a1_shop_polite.03":["Excuse me, could you show me the blue shirt?","Sorry, I meant the green one.","Thanks a lot."],
    "a1_shop_order.02":["I'd like a sandwich, please.","I'll have the soup then.","Tea, please.","How much is that?","To go, please."],
    "a1_shop_transfer.02":["I'm looking for a jacket.","Medium, please.","How much is it?","I'll take it, thanks."],
    "a1_travel_transport.03":["A single ticket to Central Station, please.","Which platform?"],
    "a1_travel_there.04":["Is there a museum near here?","Are there any cafés near here?"],
    "a1_travel_directions.04":["How do I get to the museum?","Do I turn left at the bank?"],
    "a1_travel_plans.04":["I'm going to visit a museum.","What are you going to do on Sunday?"],
    "a1_travel_reactions.03":["Sounds good!","See you outside the cinema at six."],
    "a1_travel_invite.03":["I'd love to! How about two?","Yes, three is fine.","See you at three at the main entrance."],
    "a1_travel_clarify.03":["Which day?","What time does it start?"],
    "a1_travel_ticket.02":["A return ticket to Central Station, please.","How much is it?","Which stop does the bus leave from?","When is the last bus?","Nine thirty. Thank you."],
    "a1_events_lost_property.02":["I lost my black bag yesterday.","On the train.","A notebook.","Did you find it?"],
    "a1_events_change_plans.02":["Sorry I missed our meeting. The bus didn't come.","I'm free after six.","Yes, seven is fine."],
    "a1_events_task.02":["Do you have a small blue backpack?","What colour is the other one?","Is it small?","How much is it?","I'll take the green one, please."],
    "a1_events_return.02":["I bought this jacket yesterday.","It's too small.","Yes, here it is.","Could I exchange it for a medium?","Could I have a refund, please?"],
}

class A1SessionFlowTests(unittest.TestCase):
    def test_complete_all_phases_resume_and_preserve_a0(self):
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"a1-flow.sqlite"
            public_dashboard(db,ROOT)
            session=CourseSession(db,ROOT,allow_draft=True)
            a0=session.guided_planner(DEFAULT_PROFILE)
            self.assertTrue(a0.observe("greetings.01",transcript="hello",confirmed=True))
            before=public_dashboard(db,ROOT)
            self.assertTrue(before["vocabulary"])
            seen=set()
            dialogue_turns=0
            steps=0
            from guided_lexical_packs import GuidedLexicalPacks,load_all_packs,library_groups
            for i in range(1,5):
                phase=f"a1.phase.{i:02}"
                # Reopen at every phase boundary; no level promotion or A0 reset.
                session=CourseSession(db,ROOT,allow_draft=True)
                self.assertEqual(select_guided_phase(session.practice,DEFAULT_PROFILE,"A1"),phase)
                planner=session.guided_planner(DEFAULT_PROFILE,"A1",phase)
                if i==1:
                    self.assertTrue(GuidedLexicalPacks(planner).resolve("a1_routine","skipped"))
                while True:
                    action=planner.next()
                    if action["action"]=="guided_route_complete":
                        break
                    step=action["step"]
                    self.assertNotIn(step["id"],seen)
                    seen.add(step["id"]);steps+=1
                    if step["kind"]=="conversation":
                        replies=RESPONSES[step["id"]]
                        self.assertEqual(len(replies),len(step["cues"]))
                        turns=[]
                        for cue,text in zip(step["cues"],replies):
                            turns.extend(({"role":"interlocutor","text":cue},
                                          {"role":"learner","text":text,"confirmed":True}))
                        result=planner.observe_conversation(step["id"],turns=turns,
                                     evaluate=positive_judge,transcript_reviewed=True)
                        self.assertTrue(result["accepted"],step["id"])
                        self.assertEqual(result["acoustic_status"],"not_assessed")
                        dialogue_turns+=len(replies)
                    else:
                        complete_step_fixture(self,planner,step)
                self.assertEqual(planner.completed(),set(planner.plan.steps))
            self.assertEqual(steps,259)
            self.assertEqual(dialogue_turns,85)
            self.assertTrue(set(RESPONSES)<=seen)
            self.assertEqual(select_guided_phase(session.practice,DEFAULT_PROFILE,"A1"),"a1.phase.04")
            self.assertEqual(session.practice.history(DEFAULT_PROFILE),[])
            after=public_dashboard(db,ROOT,level="A1")
            self.assertEqual(after["totals"]["completed_steps"],259)
            self.assertEqual(after["totals"]["completed_lessons"],66)
            self.assertIsNone(after["current"].get("lesson"))
            self.assertEqual(after["mastery_status"],"not_validated")
            self.assertTrue({w["id"] for w in before["vocabulary"]}<={w["id"] for w in after["vocabulary"]})
            self.assertEqual(sum(w["id"].startswith("sense.en.a1.") for w in after["vocabulary"]),30)
            self.assertEqual(len([t for t in after["current"]["topics"] if t["id"]!="a1_lexical_library"]),8)
            self.assertIn("a1_lexical_library",{t["id"] for t in after["current"]["topics"]})
            self.assertEqual(public_dashboard(db,ROOT)["totals"]["completed_steps"],1)
            # Complete the optional library using explicit simulated
            # presentations, including recovery of the skipped core block.
            groups=library_groups(planner,load_all_packs(session.practice.course))
            self.assertEqual(len(groups),4)
            self.assertEqual(sum(len(group[2]) for group in groups),248)
            for _,manager,packs in groups:
                before_route=manager.planner.completed()
                for pack in packs:
                    lesson=pack["lesson"]
                    self.assertFalse(manager.resolve(lesson,"acknowledged"))
                    self.assertTrue(manager.presented(lesson))
                    self.assertTrue(manager.resolve(lesson,"acknowledged"))
                    self.assertIsNone(manager.offer(lesson))
                self.assertEqual(manager.planner.completed(),before_route)
            self.assertEqual(library_groups(planner),[])
            complete=public_dashboard(db,ROOT,level="A1")
            self.assertEqual(complete["totals"],after["totals"])
            self.assertEqual(sum(w["id"].startswith("sense.en.a1.") for w in complete["vocabulary"]),1024)
            self.assertNotIn("a1_lexical_library",{t["id"] for t in complete["current"]["topics"]})
            self.assertEqual(complete["mastery_status"],"not_validated")
            self.assertEqual(session.practice.history(DEFAULT_PROFILE),[])
            self.assertEqual(public_dashboard(db,ROOT)["totals"]["completed_steps"],1)
            self.assertEqual(public_dashboard(db,ROOT)["vocabulary"],complete["vocabulary"])
            from ui_vocabulary import export_tsv
            import csv,io
            rows=list(csv.reader(io.StringIO(export_tsv(complete["vocabulary"])),delimiter="\t"))
            self.assertEqual(len(rows)-3,len(complete["vocabulary"]))
