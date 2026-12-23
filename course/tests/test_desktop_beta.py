import sys
import json
import tempfile
import unittest
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from desktop_protocol import DesktopPort,SessionControl
from desktop_lesson import DesktopLesson,speech_intent,spoken_choice
from course_session import CourseSession
from voice_practice import FORMATIVE_CAPABILITIES
from test_formative_voice import IO

class ProtocolTests(unittest.TestCase):
    def test_request_identity_and_pause(self):
        def emit(msg):
            if msg["event"]!="request":
                return
            port.receive({"id":msg["id"]-1,"action":"answer","text":"old"})
            port.receive({"id":msg["id"],"action":"unknown","text":"bad"})
            port.receive({"id":msg["id"],"action":"answer","text":"new"})
        port=DesktopPort([],emit)
        self.assertEqual(port.ask("answer",("answer",)),("answer","new"))
        called=[]
        port.interrupt=lambda:called.append(True)
        port.receive({"action":"pause"})
        with self.assertRaises(SessionControl) as cm:
            port.checkpoint()
        self.assertEqual(cm.exception.reason,"paused")
        port.receive({"action":"resume"})
        port.checkpoint()
        port.receive({"action":"finish"})
        with self.assertRaises(SessionControl) as cm:
            port.checkpoint()
        self.assertEqual(cm.exception.reason,"finished")
        self.assertEqual(len(called),2)
    def test_pause_invalidates_pending_request(self):
        messages=[]
        def emit(msg):
            if msg["event"]!="request":
                return
            messages.append(msg)
            if len(messages)==1:
                port.receive({"action":"pause"})
            else:
                port.receive({"id":messages[0]["id"],"action":"answer","text":"stale"})
                port.receive({"id":msg["id"],"action":"answer","text":"fresh"})
        port=DesktopPort([],emit)
        with self.assertRaises(SessionControl):
            port.ask("answer",("answer",))
        port.receive({"action":"resume"})
        self.assertEqual(port.ask("answer",("answer",)),("answer","fresh"))
        self.assertGreater(messages[1]["id"],messages[0]["id"])

class Provider:
    reviewer="deepseek:deepseek-flash"
    def select(self,name):
        self.reviewer="local:gemma-12b-q4" if name=="local" else "deepseek:deepseek-flash"
    def evaluate(self,system,user,schema):
        req=json.loads(user)
        if "role" in req:
            return json.dumps({"reply":"Nice to meet you!" if req["turns"] else "Hello! What's your name?",
                               "status":"finish" if req["turns"] else "continue"})
        return json.dumps({d:{"verdict":"correct","target":"demonstrated","evidence":"Hi, I'm Alex.","feedback_ru":"Верно.","correction":""} for d in req["dimensions"]})

class MockIO(IO):
    def close(self):
        pass

class LessonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.now=datetime(2026,1,1,tzinfo=timezone.utc)
        cls.s=CourseSession(Path(temp.name)/"p.sqlite",ROOT,allow_draft=True,
            capabilities=("written_response",*FORMATIVE_CAPABILITIES),formative_voice=True,
            capture_limit_seconds=20,clock=lambda:cls.now)
    def setUp(self):
        self.s.delete_profile("p")
    def test_voice_task_reuses_course_and_no_acoustic_credit(self):
        oid="en.a0.speaking.01.o01"
        self.s.practice.mark_taught("p",oid)
        msgs=[]
        port=DesktopPort([],msgs.append)
        lesson=DesktopLesson(self.s,Provider(),MockIO(),port,profile="p",clock=lambda:self.now)
        self.assertTrue(lesson.practice({"action":"practice","target":oid}))
        self.assertTrue(any(m["event"]=="task" and m["oral"] for m in msgs))
        self.assertTrue(any(m["event"]=="feedback" for m in msgs))
        self.assertTrue(any(m["event"]=="tutor" and "Hello" in m["text"] for m in msgs))
        row=self.s.practice.history("p")[0]
        self.assertEqual(row["rating"],"ungraded")
        self.assertNotIn("criterion",str([m for m in msgs if m["event"]=="task"]))
    def test_teaching_and_text_answer_use_structured_requests(self):
        oid="en.a0.grammar.01.o01"
        msgs=[]
        def emit(m):
            msgs.append(m)
            if m["event"]=="request":
                if m["kind"]=="teaching":
                    port.receive({"id":m["id"],"action":"continue"})
                elif m["kind"]=="answer":
                    task=next(x for x in reversed(msgs) if x["event"]=="task")
                    correct=task["options"][lesson.pilot.text.keys[task["id"]]["correct_index"]]
                    port.receive({"id":m["id"],"action":"answer","text":correct})
        port=DesktopPort([],emit)
        lesson=DesktopLesson(self.s,Provider(),MockIO(),port,profile="p",clock=lambda:self.now)
        lesson.teach({"action":"teach","target":oid})
        self.assertTrue(lesson.practice({"action":"practice","target":oid}))
        self.assertEqual(self.s.practice.history("p")[0]["rating"],"demonstrated")
        self.assertTrue(any(m["event"]=="lesson" for m in msgs))
    def test_pause_during_dialogue_leaves_attempt_open(self):
        oid="en.a0.speaking.01.o01"
        self.s.practice.mark_taught("p",oid)
        msgs=[]
        port=DesktopPort([],msgs.append)
        class PauseIO(MockIO):
            def capture(self):
                port.receive({"action":"pause"})
                return super().capture()
        lesson=DesktopLesson(self.s,Provider(),PauseIO(),port,profile="p",clock=lambda:self.now)
        with self.assertRaises(SessionControl):
            lesson.practice({"action":"practice","target":oid})
        self.assertEqual(self.s.practice.plan_target("p",oid)["action"],"resume")

    def test_russian_question_and_silence_keep_voice_attempt_and_mark_assistance(self):
        oid="en.a0.speaking.01.o01"
        self.s.practice.mark_taught("p",oid)
        msgs=[]
        def emit(m):
            msgs.append(m)
            if m["event"]=="request" and m["kind"]=="retry":
                port.receive({"id":m["id"],"action":"retry"})
        port=DesktopPort([],emit)
        class QuestionIO(MockIO):
            def __init__(self):
                super().__init__()
                self.calls=0
            def capture(self):
                self.calls+=1
                if self.calls==1:
                    return None
                r=super().capture()
                if self.calls==2:
                    r["text"]="Что это значит?"
                return r
        class QuestionProvider(Provider):
            def evaluate(self,system,user,schema):
                data=json.loads(user)
                if "question" in data:
                    return '{"reply":"Можно ответить коротко."}'
                return super().evaluate(system,user,schema)
        lesson=DesktopLesson(self.s,QuestionProvider(),QuestionIO(),port,profile="p",clock=lambda:self.now)
        self.assertTrue(lesson.practice({"action":"practice","target":oid}))
        row=self.s.practice.history("p")[0]
        self.assertTrue(row["assisted"])
        self.assertEqual(row["rating"],"ungraded")
        self.assertEqual(sum(m.get("text")=="Hello! What's your name?" for m in msgs),1)
        self.assertTrue(any(m.get("text")=="Можно ответить коротко." for m in msgs))

    def test_hands_free_teaching_question_then_silence(self):
        oid="en.a0.grammar.01.o01"
        msgs=[]
        class QuestionIO(MockIO):
            def __init__(self):
                self.calls=0
            def capture(self):
                self.calls+=1
                if self.calls==1:
                    sample=super().capture()
                    sample["text"]="Почему здесь am?"
                    return sample
                return None
        class QuestionProvider(Provider):
            def evaluate(self,system,user,schema):
                self.request=json.loads(user)
                return '{"reply":"Это форма глагола be."}'
        io=QuestionIO()
        provider=QuestionProvider()
        lesson=DesktopLesson(self.s,provider,io,DesktopPort([],msgs.append),profile="p",
                             clock=lambda:self.now,hands_free=True)
        lesson.teach({"action":"teach","target":oid})
        self.assertEqual(io.calls,2)
        self.assertEqual(provider.request["question"],"Почему здесь am?")
        self.assertFalse(any(m["event"]=="request" for m in msgs))
        self.assertIn(self.s.practice.plan_target("p",oid)["action"],("practice","present"))
    def test_hands_free_spoken_choice_not_automatically_assisted(self):
        oid="en.a0.grammar.01.o01"
        self.s.practice.mark_taught("p",oid)
        msgs=[]
        class ChoiceIO(MockIO):
            def capture(self):
                task=next(m for m in reversed(msgs) if m["event"]=="task")
                answer=lesson.pilot.text.keys[task["id"]]["correct_index"]+1
                sample=super().capture()
                sample["text"]=str(answer)
                return sample
        lesson=DesktopLesson(self.s,Provider(),ChoiceIO(),DesktopPort([],msgs.append),
                             profile="p",clock=lambda:self.now,hands_free=True)
        self.assertTrue(lesson.practice({"action":"practice","target":oid}))
        row=self.s.practice.history("p")[0]
        self.assertFalse(row["assisted"])
        self.assertEqual(row["rating"],"demonstrated")
        self.assertFalse(any(m["event"]=="request" for m in msgs))
    def test_intent_does_not_confuse_english_question_with_help(self):
        self.assertEqual(speech_intent("What's your name?"),"answer")
        self.assertEqual(speech_intent("Что значит hello?"),"help")
        self.assertEqual(speech_intent("приветствие"),"answer")
        self.assertEqual(speech_intent("не знаю"),"help")
        self.assertEqual(speech_intent("понятно"),"continue")
        self.assertEqual(spoken_choice("второй вариант",["one","two"]),"two")
        self.assertEqual(spoken_choice("вариант два",["one","two"]),"two")
        self.assertIsNone(spoken_choice("not sure",["one","two"]))
