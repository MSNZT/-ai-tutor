"""Complete A1 authored route scope and formative evidence boundaries."""
import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse
from lesson_planner import LessonPlan

class A1TravelEventsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        cls.plans=[LessonPlan(cls.course,"A1",f"a1.phase.{i:02}") for i in range(1,5)]

    def test_complete_a1_scope_and_prerequisite_chain(self):
        scope=set()
        for i,p in enumerate(self.plans):
            expected=set(self.course.phase_outcomes("A1",p.phase))
            actual={o for l in p.lessons for o in l["outcomes"]}
            self.assertEqual(actual,expected)
            self.assertFalse(actual & scope)
            scope.update(actual)
            if i:
                self.assertEqual(p.previous.route_id,self.plans[i-1].route_id)
                self.assertEqual(p.previous.digest,self.plans[i-1].digest)
            if i<3:
                self.assertEqual(p.next_phase["id"],self.plans[i+1].phase)
            else:
                self.assertIsNone(p.next_phase)
        self.assertEqual(len(scope),66)

    def test_new_route_bindings_and_modalities(self):
        for p in self.plans[2:]:
            b=self.course.guided_skills.bindings[p.route_id]
            c=self.course.guided_skills.conversations[p.route_id]
            self.assertEqual(set(b)|set(c),set(p.steps))
            self.assertFalse(set(b)&set(c))
            known=set()
            for l in p.lessons:
                for s in l["steps"]:
                    if s["kind"]=="model":
                        known.add(s["cue"])
                    elif s["kind"]=="listen_choice":
                        self.assertEqual(s["stimulus"],"")
                        self.assertIn(s["cue"],known)
                    elif s["kind"]=="conversation":
                        self.assertEqual(len(c[s["id"]].components),len(s["cues"]))
            for s in b.values():
                if s.mode=="phonetic_rehearsal":
                    self.assertIn(s.evidence,("exposure","application"))

    def test_ticket_and_backpack_require_real_information(self):
        travel,events=self.plans[2:]
        ticket=travel.steps["a1_travel_ticket.02"][1]
        backpack=events.steps["a1_events_task.02"][1]
        self.assertEqual(len(ticket["cues"]),5)
        self.assertEqual(len(backpack["cues"]),5)
        self.assertIn("twenty-five pounds",backpack["cues"][-1])
        components=self.course.guided_skills.conversations[events.route_id][backpack["id"]].components
        self.assertIn("£25",components[-1].criterion)
        self.assertIn("маленький",components[-1].criterion)

    def test_past_and_controlled_writing_contracts(self):
        p=self.plans[-1]
        self.assertEqual(p.steps["a1_events_past_questions.02"][1]["accept"],["Did you see the film?"])
        self.assertIn("I didn't buy a ticket yesterday.",p.steps["a1_events_past_questions.03"][1]["accept"])
        self.assertEqual(p.steps["a1_events_write_past.02"][1]["kind"],"write")
        self.assertEqual(p.steps["a1_events_message_transfer.02"][1]["kind"],"read_choice")

    def test_past_event_dialogues_have_contextual_purpose(self):
        p=self.plans[-1]
        conversations=self.course.guided_skills.conversations[p.route_id]
        for lid,n in (("lost_property",4),("change_plans",3),("return",5)):
            step_id=f"a1_events_{lid}.02"
            self.assertEqual(len(conversations[step_id].components),n)
            self.assertIn("английски",p.steps[step_id][1]["instruction"])
        self.assertIn("refund",conversations["a1_events_return.02"].components[-1].criterion)

    def test_authored_dialogue_board_not_inherited_from_bank(self):
        from guided_conversation import conversation_stimulus,validate_step
        from lesson_planner import normalize
        from copy import deepcopy
        count=0
        for p in self.plans:
            for lesson,step in p.steps.values():
                if step["kind"]!="conversation":
                    continue
                count+=1
                self.assertTrue(step["role_context"].strip())
                self.assertEqual(conversation_stimulus(step,{"stimulus":"UNRELATED BANK CASE"}),step["role_context"])
                validate_step(self.course,"A1",lesson,step,p.known,normalize)
                bad=deepcopy(step)
                bad["role_context"]={"private_key":"not public"}
                with self.assertRaisesRegex(ValueError,"public fixed conversation"):
                    validate_step(self.course,"A1",lesson,bad,p.known,normalize)
        self.assertEqual(count,32)
        order=self.plans[1].steps["a1_shop_order.02"][1]
        self.assertIn("Soup £5",order["role_context"])
        self.assertIn("Tea £2",order["role_context"])
        ticket=self.plans[2].steps["a1_travel_ticket.02"][1]
        self.assertNotIn("£8",ticket["role_context"])
        self.assertNotIn("9:30",ticket["role_context"])
        backpack=self.plans[3].steps["a1_events_task.02"][1]
        self.assertIn("Budget £30",backpack["role_context"])
        self.assertNotIn("£25",backpack["role_context"])
        self.assertEqual(conversation_stimulus({},{"stimulus":"Legacy"}),"Legacy")
