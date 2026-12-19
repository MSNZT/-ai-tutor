"""B1 adaptive conversation contract; deterministic fake provider, no mastery."""
import json
import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse
from free_talk_a1 import DialogueA1,DialogueA2,DialogueB1,load_topics

class B1ConversationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))

    def test_topics_are_distinct_and_level_scoped(self):
        topics=load_topics(self.course,"B1")
        self.assertEqual(len(topics),16)
        self.assertEqual(len({t.id for t in topics}),16)
        self.assertEqual(len(load_topics(self.course,"A1")),8)
        self.assertEqual(len(load_topics(self.course,"A2")),8)

    def test_respond_to_learner_initiative_and_help(self):
        d=DialogueB1(load_topics(self.course,"B1")[0])
        self.assertEqual(d.start().spoken,(d.topic.opening,))
        def judge(system,user,schema):
            payload=json.loads(user)
            self.assertEqual(payload["level"],"B1")
            self.assertIn("инициативу ученика",system)
            self.assertIn("не усложняй до B2",system)
            self.assertEqual(payload["learner"],"I've been learning for a year. How about you?")
            self.assertEqual(payload["history"][0]["text"],d.topic.opening)
            return json.dumps({"reply":"I've been learning Spanish for six months.","help_ru":"","action":"continue"})
        turn=d.respond("I've been learning for a year. How about you?",judge)
        self.assertIn("Spanish",turn.spoken[0])
        self.assertEqual(d.count,1)
        self.assertEqual(d.respond("Please repeat").spoken,turn.spoken)
        self.assertEqual(d.count,1)
        turn=d.respond("Что значит coming along?",lambda *_:json.dumps(
            {"reply":"How is your English improving?","help_ru":"Coming along — продвигаться.","action":"help"}))
        self.assertIn("продвигаться",turn.notice)
        self.assertFalse(turn.finished)
        self.assertTrue(d.respond("Bye").finished)

    def test_provider_failure_never_commits_turn(self):
        d=DialogueB1(load_topics(self.course,"B1")[0],max_turns=2)
        d.start()
        before=list(d.history)
        for raw in ("{}",'{"reply":"hi","reply":"bye","help_ru":"","action":"continue"}',
                    '{"reply":"Привет","help_ru":"","action":"continue"}'):
            turn=d.respond("I've been studying for a year.",lambda *_:raw)
            self.assertEqual(turn.spoken,())
            self.assertEqual(d.count,0)
            self.assertEqual(d.history,before)
        ok=lambda *_:json.dumps({"reply":"That sounds interesting.","help_ru":"","action":"continue"})
        self.assertFalse(d.respond("I've been studying for a year.",ok).finished)
        self.assertTrue(d.respond("I've enjoyed it.",ok).finished)

    def test_lower_level_defaults_preserved(self):
        self.assertEqual(DialogueA1(load_topics(self.course)[0]).level,"A1")
        self.assertEqual(DialogueA2(load_topics(self.course,"A2")[0]).level,"A2")
        self.assertEqual(DialogueB1(load_topics(self.course,"B1")[0]).max_turns,12)
