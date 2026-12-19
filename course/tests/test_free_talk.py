import json
import sys
import tempfile
import unittest
from pathlib import Path
from datetime import datetime,timezone

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from free_talk import TOPICS,PHRASES,Dialogue,AdaptiveDialogueA0,available,recognized_act,classify
from free_talk_desktop import FreeTalkDesktop
from course_session import CourseSession
from desktop_lesson import DesktopLesson
from desktop_protocol import DesktopPort
from voice_practice import FORMATIVE_CAPABILITIES

def topic(id):
    return next(t for t in TOPICS if t.id==id)

class FreeTalkLogicTests(unittest.TestCase):
    def test_natural_reciprocal_name(self):
        d=Dialogue(topic("introduction"),{"name":"name"})
        self.assertEqual(d.start().spoken,("Hi!",))
        self.assertEqual(d.respond("Hi!").spoken,("What's your name?",))
        self.assertEqual(d.respond("My name is Alex. And you?").spoken,("I'm Sam.","Nice to meet you."))
        t=d.respond("Nice to meet you too.")
        self.assertEqual(t.spoken,("See you later!",))
        self.assertTrue(t.finished)

    def test_question_only_does_not_consume_current_question(self):
        d=Dialogue(topic("personal"),{"origin":"origin","location":"location","age":"age"})
        d.start()
        self.assertEqual(d.respond("Hello").spoken,("Where are you from?",))
        self.assertEqual(d.respond("Where are you from?").spoken,("I'm from Germany.",))
        self.assertEqual(d.slot,"origin")
        self.assertEqual(d.respond("I'm from Poland").spoken,("Where are you?",))
        self.assertEqual(d.respond("Where are you?").spoken,("I'm in Berlin.",))
        self.assertEqual(d.slot,"location")
        self.assertEqual(d.respond("I'm in Warsaw").spoken,("How old are you?",))

    def test_request_can_reverse_roles(self):
        d=Dialogue(topic("request"),{"pen":"give"})
        d.start()
        self.assertEqual(d.respond("Can I have a pen, please?").spoken,("Here you are.",))
        self.assertEqual(d.slot,"thank")
        t=d.respond("Thank you")
        self.assertTrue(t.finished)
        self.assertEqual(t.spoken,("You're welcome.","Bye!"))

    def test_help_replay_and_unknown_questions_do_not_advance(self):
        d=Dialogue(topic("introduction"),{"name":"name"})
        d.start()
        d.respond("Hi")
        self.assertEqual(d.respond("Please repeat").spoken,("What's your name?",))
        self.assertIn("Как тебя зовут",d.respond("I don't understand").notice)
        self.assertEqual(d.count,1)
        self.assertFalse(d.respond("How old are you?").spoken)
        self.assertEqual(d.slot,"name")
        self.assertTrue(d.respond("Bye").finished)

    def test_provider_is_intent_only(self):
        d=Dialogue(topic("introduction"),{"name":"name"})
        d.start()
        d.respond("Hi")
        calls=[]
        def classify_name(system,user,schema):
            calls.append(json.loads(user))
            return '{"act":"answer"}'
        self.assertEqual(d.respond("Alex",classify_name).spoken,("Nice to meet you.",))
        self.assertEqual(calls,[{"current_topic":"name","learner":"Alex"}])
        self.assertEqual(classify(lambda *args:'{"act":"answer","reply":"New phrase"}',"x","name",{}),"uncertain")
        self.assertEqual(classify(lambda *args:'{"act":"question_age"}',"x","name",{}),"uncertain")
        self.assertEqual(classify(lambda *args:'garbage',"x","name",{}),"uncertain")

    def test_turn_budget_and_no_untaught_reply(self):
        d=Dialogue(topic("introduction"),{"name":"name"},max_turns=2)
        d.start()
        d.respond("Hi")
        self.assertFalse(d.respond("Where are you from?").spoken)
        t=d.respond("What's your name?")
        self.assertEqual(t.spoken,("I'm Sam.","Bye!"))
        self.assertTrue(t.finished)

    def test_adaptive_dialogue_uses_known_phrases_and_keeps_help_separate(self):
        d=AdaptiveDialogueA0(topic("introduction"),{"name":"name"})
        self.assertEqual(d.start().spoken,("Hi!",))
        self.assertFalse(d.respond("Hi",lambda *args:'{"keys":["bye"],"action":"finish"}').spoken)
        self.assertFalse(d.respond("Hi",lambda *args:'{"keys":["ask_age"],"action":"continue"}').spoken)
        self.assertEqual(d.count,0)
        def choose(system,user,schema):
            payload=json.loads(user)
            self.assertIn("ask_name",payload["available_phrases"])
            self.assertNotIn("ask_age",payload["available_phrases"])
            return '{"keys":["ask_name"],"action":"continue"}'
        self.assertEqual(d.respond("Hello",choose).spoken,("What's your name?",))
        self.assertIn("Hey",d.respond("Как ещё поздороваться?",lambda *args:'{"reply":"Можно сказать Hey — это новое неформальное приветствие.","action":"help"}').notice)
        self.assertEqual(d.count,1)
        self.assertEqual(d.respond("I'm Alex",lambda *args:'{"keys":["meet"],"action":"continue"}').spoken,("Nice to meet you.",))

    def test_greetings_language_question_not_translation_of_last_line(self):
        d=Dialogue(topic("greetings"),{})
        d.start()
        self.assertIn("Hey",d.respond("Как ещё можно поздороваться?",lambda *args:'{"reply":"Можно сказать Hey.","action":"help"}').notice)
        self.assertEqual(d.count,0)

    def test_cafe_adaptive_role_and_specific_clarification(self):
        d=AdaptiveDialogueA0(topic("cafe"),{})
        self.assertEqual(d.start().spoken,("What would you like?",))
        self.assertEqual(d.respond("Tea please",lambda *args:'{"keys":["cafe_give"],"action":"continue"}').spoken,("Here you are.",))
        self.assertEqual(d.respond("How much is it?",lambda *args:'{"keys":["five_pounds"],"action":"continue"}').spoken,("Five pounds.",))
        help_turn=d.respond("ta?",lambda *args:'{"keys":[],"action":"clarify","help_ru":"Если я правильно расслышал, уточни, пожалуйста, что хочешь заказать."}')
        self.assertIn("уточни",help_turn.notice)
        self.assertEqual(d.count,2)
        self.assertFalse(help_turn.finished)

    def test_model_reordering_is_not_a_lexical_or_open_task_match(self):
        from short_transcript import reordered_imitation
        step={"kind":"model","cue":"I am Sam."}
        self.assertTrue(reordered_imitation(step,"Am I Sam?"))
        self.assertFalse(reordered_imitation(step,"I am Alex."))
        self.assertFalse(reordered_imitation(step,"I am Sam."))
        self.assertFalse(reordered_imitation({**step,"kind":"personal"},"Am I Sam?"))

    def test_explicit_english_metalinguistic_questions(self):
        from guided_tutor import explicit_language_question
        self.assertTrue(explicit_language_question("What does Hello mean?"))
        self.assertTrue(explicit_language_question("How can I pronounce it?"))
        self.assertFalse(explicit_language_question("How old are you?"))
        self.assertFalse(explicit_language_question("What is your name?"))

class FreeTalkRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.session=CourseSession(Path(temp.name)/"p.sqlite",ROOT,allow_draft=True,
            capabilities=("written_response",*FORMATIVE_CAPABILITIES),formative_voice=True,
            clock=lambda:datetime(2026,1,1,tzinfo=timezone.utc))

    def setUp(self):
        self.session.delete_profile("p")

    def teach_greetings(self):
        p=self.session.guided_planner("p")
        for sid,answer in (("greetings.01","hello"),("greetings.02","hi"),("greetings.03","hi"),("greetings.04","bye")):
            self.assertTrue(p.observe(sid,transcript=answer,confirmed=True))
        return p

    def test_only_actually_presented_topics_available(self):
        p=self.session.guided_planner("p")
        self.assertEqual(available(p),((),{}))
        p=self.teach_greetings()
        topics,answers=available(p)
        self.assertEqual([t.id for t in topics],["greetings"])
        self.assertEqual(answers,{})
        self.assertEqual(available(self.session.guided_planner("other")),((),{}))

    def test_no_progress_or_grade_from_free_talk(self):
        p=self.teach_greetings()
        before=p.history_snapshot()
        events=[]
        class IO:
            def __init__(self):self.responses=["Hi"]
            def speak(self,text):pass
            def capture(self):return {"text":self.responses.pop(0),"confirmed":True,"transcript_reviewed":False}
            def close(self):pass
        class Provider:
            reviewer="local:fixture"
            def evaluate(self,*args):raise AssertionError("Common turns require no provider")
        port=None
        def emit(event):
            events.append(event)
            if event["event"]=="request":
                if event["kind"]=="confirm":raise AssertionError("Ungraded rehearsal does not require confirmation")
                if event["kind"]=="start":port.receive({"id":event["id"],"action":"start"})
                elif event["kind"]=="free_topic":
                    port.receive({"id":event["id"],"action":"answer","text":"Приветствие и прощание"})
        port=DesktopPort([],emit)
        host=DesktopLesson(self.session,Provider(),IO(),port,profile="p",phase="a0.phase.01")
        FreeTalkDesktop(host).run()
        self.assertEqual(before,p.history_snapshot())
        self.assertEqual(self.session.practice.history("p"),[])
        self.assertIn("Bye!",[e.get("text") for e in events if e["event"]=="tutor"])
        self.assertTrue(any(e.get("reason")=="free_talk_complete" for e in events))
        self.assertFalse(any(e["event"]=="guided_progress" for e in events))

    def test_no_redundant_followup_after_greetings(self):
        p=self.teach_greetings()
        events=[]
        class IO:
            def speak(self,text):raise AssertionError("Declined conversation must not speak")
            def close(self):pass
        class Provider:
            reviewer="local:fixture"
        port=None
        def emit(event):
            events.append(event)
            if event["event"]=="request":
                self.assertEqual(event["kind"],"free_followup")
                port.receive({"id":event["id"],"action":"stop"})
        port=DesktopPort([],emit)
        host=DesktopLesson(self.session,Provider(),IO(),port,profile="p",phase="a0.phase.01")
        free=FreeTalkDesktop(host)
        self.assertFalse(free.offer_after_lesson("greetings"))
        self.assertEqual(events,[])
        p.observe("greetings.05",transcript="bye",confirmed=True)
        p.observe("greetings.06",transcript="hello",confirmed=True)
        before=p.history_snapshot()
        self.assertFalse(free.offer_after_lesson("name"))
        self.assertEqual(events,[])
        self.assertFalse(free.offer_after_lesson("greetings"))
        self.assertEqual(events,[])
        self.assertEqual(p.history_snapshot(),before)
