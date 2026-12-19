"""Progressive open comprehension: authored source, hidden playback, grounded grading."""
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse
from guided_transfer import load_transfer,public_task,grade_writing,OPEN_LISTENING_BOUNDS
from guided_transfer_desktop import run_transfer

class ProgressiveListeningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))

    def test_scoped_progression_and_hidden_payload(self):
        for level,count,phases in (
                ("A1",3,{"02","03","04"}),("A2",3,{"02","03","04"}),
                ("B1",4,{"01","02","03","04"}),("B2",4,{"01","02","04"})):
            tasks=[t for ts in load_transfer(self.course,level).values()
                   for t in ts if t["kind"]=="listening_open"]
            self.assertEqual(len(tasks),count)
            self.assertEqual({t["id"].split(".")[2] for t in tasks},phases)
            low,high=OPEN_LISTENING_BOUNDS[level]
            for t in tasks:
                self.assertTrue(low<=len(t["audio"].split())<=high)
                public=public_task(t)
                self.assertEqual(public["options"],[])
                self.assertFalse({"audio","criteria","answer","review_tip"}&set(public))
                self.assertNotIn(t["audio"],json.dumps(public,ensure_ascii=False))
                self.assertNotIn("word_range",public)
        combined=next(t for ts in load_transfer(self.course,"B1").values()
                      for t in ts if t["id"]=="b1.transfer.04.event_open")
        self.assertIn("Original notice:",public_task(combined)["stimulus"])

    def test_comprehension_russian_and_english_not_writing_grade(self):
        task=next(t for ts in load_transfer(self.course,"A1").values()
                  for t in ts if t["kind"]=="listening_open")
        for answer in ("В девять, двенадцать фунтов, в воскресенье.",
                       "Nine, twelve pounds, Sunday."):
            def judge(system,user,schema):
                data=json.loads(user)
                self.assertEqual(data["audio_transcript"],task["audio"])
                self.assertEqual(data["learner_text"],answer)
                self.assertIn("не оценивай грамматику",system.lower())
                return json.dumps({k:{"status":"demonstrated","evidence":answer}
                                   for k in schema["required"]})
            self.assertEqual(grade_writing(task,answer,judge)["status"],"demonstrated")
            self.assertEqual(grade_writing(task,answer,lambda *_:"{}")["status"],"unavailable")
            self.assertEqual(grade_writing(task,answer,lambda *_:json.dumps(
                {c["id"]:{"status":"demonstrated","evidence":"invented quotation"}
                 for c in task["criteria"]}))["status"],"unavailable")
        self.assertEqual(grade_writing(task,"",lambda *_:None)["status"],"invalid_input")
        self.assertEqual(grade_writing(task,"В девять.",lambda *_:json.dumps(
            {c["id"]:{"status":"missing","evidence":""}
             for c in task["criteria"]}))["status"],"needs_review")

    def test_runtime_replay_and_no_transcript_in_events(self):
        task=next(t for ts in load_transfer(self.course,"B2").values()
                  for t in ts if t["kind"]=="listening_open")
        offered=iter([task,None])
        replies=iter([("answer","Начать"),("replay",""),("answer","Ответ.")])
        events=[]; spoken=[]; playback=[]; counts=[]
        host=SimpleNamespace(current_task=None,emit=lambda event,**payload:events.append((event,payload)),
                             status=lambda _:None,evaluate=lambda *_:None,
                             port=SimpleNamespace(ask=lambda *a,**kw:next(replies)))
        runtime=SimpleNamespace(host=host,say=spoken.append,
                                play_hidden=lambda step:playback.append(step["cue"]))
        transfer=SimpleNamespace(pending=lambda:True,offer=lambda:next(offered),
                                 presented=lambda tid:counts.append(len(playback)) or True,
                                 resolve=lambda *a,**kw:{"status":"demonstrated","missing":[]})
        with patch("guided_transfer_desktop.GuidedTransfer",return_value=transfer):
            self.assertTrue(run_transfer(runtime,SimpleNamespace(plan=SimpleNamespace(level="B2"))))
        self.assertEqual(playback,[task["audio"],task["audio"]])
        self.assertEqual(counts,[1,2])
        self.assertNotIn(task["audio"],json.dumps(events,ensure_ascii=False))
        self.assertNotIn(task["audio"]," ".join(spoken))
        self.assertIsNone(host.current_task)

    def test_hidden_playback_does_not_use_normal_speech(self):
        from guided_desktop import GuidedDesktopLesson
        private=[]; public=[]
        runtime=SimpleNamespace(host=SimpleNamespace(
            port=SimpleNamespace(checkpoint=lambda:None),
            io=SimpleNamespace(speak=public.append,speak_hidden=private.append)))
        GuidedDesktopLesson.play_hidden(runtime,{"cue":"A private source."})
        self.assertEqual(private,["A private source."])
        self.assertEqual(public,[])
