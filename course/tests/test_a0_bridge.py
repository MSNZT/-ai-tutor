"""Bounded A0 bridge: formative teaching, not independent certification."""
import sys,json,shutil,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse
from lesson_planner import LessonPlan
from guided_conversation import _speech_act_supported,grade_components
from guided_test_fixtures import positive_judge,dialogue_responses

class A0BridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        cls.personal=LessonPlan(cls.course,"A0","a0.phase.02")
        cls.objects=LessonPlan(cls.course,"A0","a0.phase.03")

    def test_new_steps_bound_and_audio_hidden(self):
        for plan,expected in ((self.personal,28),(self.objects,11)):
            bindings=self.course.guided_skills.bindings[plan.route_id]
            dialogues=self.course.guided_skills.conversations.get(plan.route_id,{})
            steps=[s for sid,(_,s) in plan.steps.items() if sid.startswith("bridge_")]
            self.assertEqual(len(steps),expected)
            for s in steps:
                self.assertIn(s["id"],dialogues if s["kind"]=="conversation" else bindings)
                if s["kind"]=="listen_choice":
                    self.assertEqual(s["stimulus"],"")
                    self.assertTrue(s["cue"])
                    self.assertEqual(len(s["accept"]),1)
                    self.assertIn(s["accept"][0],s["options"])

    def test_bridge_preserves_existing_route_and_step_fingerprints(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            shutil.copytree(ROOT/"authoring"/"lessons",root/"authoring"/"lessons")
            index=root/"authoring"/"lessons"/"index.json"
            original=json.loads(index.read_bytes())
            course=self.course
            class Old:
                package=SimpleNamespace(root=root)
                def __getattr__(self,key):
                    return getattr(course,key)
            # Compare actual historical prefixes, never remove an earlier
            # addendum while retaining a later one authored against it.
            core={"a0_core_personal.json","a0_core_objects.json","a0_core_exchange.json"}
            bridge={"a0_personal_bridge.json","a0_objects_cafe.json"}
            from copy import deepcopy
            transfer={"a0_objects_transfer_core.json","a0_exchange_transfer_core.json"}
            service={"a0_service_dialogues.json"}
            plural={"a0_objects_regular_plural.json"}
            for excluded in (plural,plural|service,plural|service|transfer,
                             plural|service|transfer|core,plural|service|transfer|core|bridge):
                data=deepcopy(original)
                for route in data["routes"]:
                    if "late_addenda" in route:
                        previous=route["late_addenda"]
                        route["late_addenda"]=[p for p in previous if p not in excluded]
                        self.assertEqual(route["late_addenda"],previous[:len(route["late_addenda"])])
                        if not route["late_addenda"]:
                            route.pop("late_addenda")
                index.write_text(json.dumps(data),encoding="utf-8")
                for phase in ("a0.phase.01","a0.phase.02","a0.phase.03","a0.phase.04"):
                    current=LessonPlan(course,"A0",phase)
                    legacy=LessonPlan(Old(),"A0",phase)
                    self.assertEqual(current.digest,legacy.digest)
                    self.assertEqual(current.compatibility_content_digest,legacy.compatibility_content_digest)
                    self.assertTrue(set(legacy.steps)<=set(current.steps))
                    for sid in legacy.steps:
                        self.assertEqual(current.step_digest(sid),legacy.step_digest(sid),sid)

    def test_cafe_order_has_two_choices(self):
        order=next(s for _,s in self.objects.steps.values() if s["id"].startswith("bridge_cafe.") and s["kind"]=="respond")
        self.assertTrue(self.objects.matches(order,"Water, please."))
        self.assertTrue(self.objects.matches(order,"Tea, please."))
        self.assertFalse(self.objects.matches(order,"A pen, please."))
        self.assertEqual(order["reply"],"Here you are.")
        price=next(s for _,s in self.objects.steps.values() if s["id"].startswith("bridge_cafe.") and s.get("reply")=="Two pounds.")
        self.assertTrue(self.objects.matches(price,"How much is it?"))

    def test_reciprocal_preference_is_not_self_question(self):
        for phrase in ("And you?","What about you?","Do you like tea?","Do you enjoy tea?"):
            self.assertTrue(_speech_act_supported("preference_question",phrase,phrase,len(phrase)),phrase)
        for phrase in ("Do I like tea?","Do you work?","I like tea.","Does she like tea?"):
            self.assertFalse(_speech_act_supported("preference_question",phrase,phrase,len(phrase)),phrase)
        step=self.personal.steps["bridge_preferences.05"][1]
        components=self.course.guided_skills.conversations[self.personal.route_id][step["id"]].components
        turns=[{"role":role,"text":text} for cue,answer in zip(step["cues"],dialogue_responses(step))
               for role,text in (("interlocutor",cue),("learner",answer))]
        self.assertTrue(grade_components(step,components,turns,positive_judge,"A0")["accepted"])
        turns[-1]["text"]="No, I don't. Do I like tea?"
        self.assertFalse(grade_components(step,components,turns,positive_judge,"A0")["accepted"])

    def test_listening_choices_do_not_use_constant_correct_position(self):
        for lesson_id in ("bridge_prices","bridge_weekdays","bridge_dates"):
            choices=[s for _,s in self.personal.steps.values()
                     if s["id"].startswith(lesson_id+".") and s["kind"]=="listen_choice"]
            self.assertEqual({s["options"].index(s["accept"][0]) for s in choices},{0,1,2})
