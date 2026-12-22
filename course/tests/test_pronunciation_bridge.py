"""Playback-only practice contract; no real models or recordings."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT),str(ROOT/"scripts")]
from course_pronunciation_bridge import practice
from course.ui_pronunciation import BY_ID,examples

class FakePort:
    def __init__(self,choices):
        self.events=[]
        self.choices=iter(choices)
    def emit(self,row):
        self.events.append(row)
    def checkpoint(self):
        pass
    def ask(self,kind,actions):
        assert kind.startswith("pronunciation_")
        choice=next(self.choices)
        assert choice in actions
        return choice,""

class PronunciationBridgeTests(unittest.TestCase):
    def setUp(self):
        self.unit=BY_ID["en.pron.w-v"]
        self.played=[]
        self.rendered=[]
    def render(self,text):
        self.rendered.append(text)
        return b"fixture"
    @patch("course_pronunciation_bridge.wave_duration",return_value=1)
    def test_listen_replay_then_acknowledge(self,_):
        texts=examples(self.unit)
        port=FakePort(["continue","replay",*["continue"]*len(texts)])
        self.assertTrue(practice(port,self.unit,self.render,self.played.append))
        self.assertEqual(self.rendered,list(texts))
        self.assertEqual(len(self.played),len(texts)+1)
        self.assertFalse(any(row["event"] in ("capture","phoneme","transcript","feedback") for row in port.events))
    @patch("course_pronunciation_bridge.wave_duration",return_value=1)
    def test_stopping_does_not_complete(self,_):
        port=FakePort(["continue","stop"])
        self.assertFalse(practice(port,self.unit,self.render,self.played.append))
        self.assertEqual(len(self.played),1)
    @patch("course_pronunciation_bridge.wave_duration",return_value=1)
    def test_failed_playback_cannot_be_acknowledged(self,_):
        port=FakePort(["continue","stop"])
        def fail(_):
            raise RuntimeError("fixture")
        self.assertFalse(practice(port,self.unit,self.render,fail))
        self.assertEqual([r["lesson_completed"] for r in port.events if r["event"]=="guided_progress"],[0])
