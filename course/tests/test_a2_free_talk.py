"""A2 adaptive conversation topic gates and provider contract (simulated provider)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from course_session import CourseSession
from free_talk import available
from free_talk_a1 import DialogueA1,DialogueA2,load_topics
from ui_catalog import public_dashboard
from guided_test_fixtures import create_ui_profile

class A2TalkTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db=Path(self.tmp.name)/"test.sqlite"
        self.session=CourseSession(self.db,ROOT,allow_draft=True)
        self.profile=create_ui_profile(self.session)
        self.course=self.session.practice.course
        self.planner=self.session.guided_planner(self.profile,"A2","a2.phase.01")

    def test_scoped_topics_and_no_automatic_unlock(self):
        self.assertEqual(len(load_topics(self.course,"A2")),8)
        self.assertEqual(len(load_topics(self.course,"A1")),8)
        self.assertEqual(available(self.planner),((),{}))
        self.assertEqual(public_dashboard(self.db,ROOT,level="A2")["current"]["topics"],[])

    def test_level_reciprocity_help_and_repeat(self):
        d=DialogueA2(load_topics(self.course,"A2")[0])
        self.assertEqual(d.start().spoken,(d.topic.opening,))
        def judge(system,user,schema):
            payload=json.loads(user)
            self.assertEqual(payload["level"],"A2")
            self.assertIn("Present Perfect",system)
            self.assertNotIn("английского A1",system)
            self.assertEqual(payload["learner"],"I have been to London. And you?")
            return json.dumps({"reply":"I've been there too! What did you enjoy?","help_ru":"","action":"continue"})
        turn=d.respond("I have been to London. And you?",judge)
        self.assertIn("I've been there too",turn.spoken[0])
        self.assertEqual(d.respond("Please repeat").spoken,turn.spoken)
        self.assertEqual(d.count,1)
        help_turn=d.respond("Что значит enjoy?",lambda *_:json.dumps(
            {"reply":"What did you like?","help_ru":"Enjoy — получать удовольствие.","action":"help"}))
        self.assertIn("удовольствие",help_turn.notice)
        self.assertFalse(help_turn.finished)
        self.assertTrue(d.respond("Bye").finished)
        self.assertEqual(self.planner.completed(),set())
        self.assertEqual(self.session.practice.history(self.profile),[])

    def test_invalid_provider_output_never_advances(self):
        d=DialogueA2(load_topics(self.course,"A2")[0],max_turns=2)
        d.start()
        initial=list(d.history)
        for raw in ("{}",'{"reply":"hi","reply":"bye","help_ru":"","action":"continue"}',
                    '{"reply":"Привет","help_ru":"","action":"continue"}',
                    '{"reply":"","help_ru":"","action":"continue"}'):
            t=d.respond("I visited London last year.",lambda *_:raw)
            self.assertEqual(t.spoken,())
            self.assertEqual(d.count,0)
            self.assertEqual(d.history,initial)
        valid=lambda *_:json.dumps({"reply":"That sounds nice!","help_ru":"","action":"continue"})
        self.assertFalse(d.respond("I visited London.",valid).finished)
        self.assertTrue(d.respond("I liked the museum.",valid).finished)
        self.assertEqual(self.planner.completed(),set())

    def test_a1_default_prompt_is_unchanged(self):
        d=DialogueA1(load_topics(self.course)[0])
        d.start()
        def judge(system,user,schema):
            self.assertEqual(json.loads(user)["level"],"A1")
            self.assertIn("английского A1",system)
            return json.dumps({"reply":"Nice!","help_ru":"","action":"continue"})
        self.assertEqual(d.respond("I get up at eight.",judge).spoken,("Nice!",))
