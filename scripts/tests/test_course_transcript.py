"""Model-free acceptance boundary tests for learner history."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/"scripts"),str(ROOT)]
from course.desktop_protocol import DesktopPort,learner_event
from course.desktop_lesson import DesktopLesson


class HistoryTests(unittest.TestCase):
    def ask(self,kind,actions,commands,**payload):
        rows=[]
        def emit(row):
            rows.append(row)
            if row["event"]=="request":
                for offset,action,text in commands:
                    port.receive({"id":row["id"]+offset,"action":action,"text":text})
        port=DesktopPort([],emit)
        result=port.ask(kind,actions,timeout=.2,**payload)
        return result,[row for row in rows if row["event"]=="transcript"]

    def test_edit_is_committed_once_not_before_confirmation(self):
        result,turns=self.ask("confirm",("confirm","discard"),
            [(-1,"confirm","stale"),(0,"confirm","I am Sam."),(0,"confirm","duplicate")],
            text="I am sand")
        self.assertEqual(result,("confirm","I am Sam."))
        self.assertEqual(turns,[learner_event("I am Sam.")])

    def test_discard_empty_and_timeout_have_no_history(self):
        for action,value in (("discard","I am sand"),("confirm",""),("confirm","/discard")):
            with self.subTest(action=action,value=value):
                result,turns=self.ask("confirm",("confirm","discard"),[(0,action,value)],text="ASR candidate")
                self.assertEqual(result[0],"discard")
                self.assertEqual(turns,[])
        result,turns=self.ask("confirm",("confirm","discard"),[],text="ASR candidate")
        self.assertEqual(result[0],"timeout")
        self.assertEqual(turns,[])

    def test_written_voice_and_question_actions_are_distinct(self):
        for kind,action,mode in (("answer","answer","written"),("guided_answer","answer","written"),
                                 ("remote_capture","answer_text","written"),
                                 ("remote_capture","question_text","question"),
                                 ("teaching","question_text","question")):
            with self.subTest(kind=kind,action=action):
                result,turns=self.ask(kind,(action,),[(0,action,"  Hello  ")])
                self.assertEqual(result,(action,"  Hello  "))
                self.assertEqual(turns,[learner_event("Hello",input_mode=mode)])
        for kind,action in (("free_topic","answer"),("guided_answer","skip"),("remote_capture","upload")):
            _,turns=self.ask(kind,(action,),[(0,action,"control data")])
            self.assertEqual(turns,[])

    def test_diagnostic_acceptance_uses_original_candidate_only(self):
        result,turns=self.ask("diagnostic_transcript",("accept_transcript","retry","skip"),
            [(0,"accept_transcript","changed"),(0,"accept_transcript","")],text="Hi. I am Alex.")
        self.assertEqual(result,("accept_transcript",""))
        self.assertEqual(turns,[learner_event("Hi. I am Alex.")])
        _,turns=self.ask("diagnostic_transcript",("accept_transcript","retry","skip"),
            [(0,"retry","")],text="Incorrect ASR")
        self.assertEqual(turns,[])

    def test_auto_capture_waits_for_guided_resolution(self):
        host=DesktopLesson.__new__(DesktopLesson)
        host.port=Mock()
        host.io=Mock()
        host.io.capture.return_value={"text":"Hello","confirmed":True,"automatic":True,"transcript_reviewed":False}
        host.raw_capture()
        host.port.emit.assert_not_called()
        host.automatic_learner_turn("Hello")
        host.port.emit.assert_called_once_with(learner_event("Hello",automatic=True))
        host.port.emit.reset_mock()
        # A non-guided automatic capture is consumed immediately.
        host.io.capture.return_value={"text":"Hello","confirmed":True,"automatic":True}
        host.raw_capture()
        host.port.emit.assert_called_once_with(learner_event("Hello",automatic=True))
        host.port.emit.reset_mock()
        host.io.capture.return_value={"text":"Hi","confirmed":True,"automatic":False,"transcript_reviewed":True}
        host.raw_capture()
        host.port.emit.assert_not_called()  # already emitted by confirmation


if __name__=="__main__":
    unittest.main()
