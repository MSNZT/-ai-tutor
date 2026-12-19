"""A1 conversation topic gates and provider contract, no real model."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from course_session import CourseSession
from free_talk import available
from free_talk_a1 import DialogueA1,load_topics
from ui_catalog import DEFAULT_PROFILE

class A1TalkTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.session=CourseSession(Path(self.tmp.name)/"test.sqlite",ROOT,allow_draft=True)
        self.course=self.session.practice.course
        self.planner=self.session.guided_planner(DEFAULT_PROFILE,"A1","a1.phase.01")

    def test_topic_gated_by_completed_lessons(self):
        self.assertEqual(len(load_topics(self.course)),8)
        self.assertEqual(available(self.planner),((),{}))
        self.assertTrue(self.planner.observe("a1_routine.01",transcript="continue",confirmed=True,source="acknowledgement"))
        self.assertEqual(available(self.planner),((),{}))

    def test_reciprocal_reply_and_help_not_fixed_question_sequence(self):
        topic=load_topics(self.course)[0]
        d=DialogueA1(topic)
        self.assertEqual(d.start().spoken,(topic.opening,))
        def judge(system,user,schema):
            payload=json.loads(user)
            self.assertEqual(payload["learner"],"I get up at eight. And you?")
            return json.dumps({"reply":"I get up at seven. Do you have breakfast at home?","help_ru":"","action":"continue"})
        turn=d.respond("I get up at eight. And you?",judge)
        self.assertIn("I get up at seven",turn.spoken[0])
        self.assertEqual(d.respond("Please repeat").spoken,turn.spoken)
        self.assertEqual(d.count,1)
        help_turn=d.respond("Что значит breakfast?",lambda *_:json.dumps({"reply":"Do you eat breakfast at home?","help_ru":"Breakfast — завтрак.","action":"help"}))
        self.assertIn("завтрак",help_turn.notice)
        self.assertFalse(help_turn.finished)
        self.assertTrue(d.respond("Bye").finished)

    def test_invalid_provider_output_never_speaks_or_advances(self):
        d=DialogueA1(load_topics(self.course)[0],max_turns=2)
        d.start()
        for raw in ("{}",'{"reply":"hi","reply":"bye","help_ru":"","action":"continue"}',
                    '{"reply":"Привет","help_ru":"","action":"continue"}'):
            t=d.respond("I work at home.",lambda *_:raw)
            self.assertEqual(t.spoken,())
            self.assertEqual(d.count,0)
        valid=lambda *_:json.dumps({"reply":"That sounds nice!","help_ru":"","action":"continue"})
        self.assertFalse(d.respond("I work at home.",valid).finished)
        self.assertTrue(d.respond("I like my job.",valid).finished)
        self.assertEqual(self.planner.completed(),set())
