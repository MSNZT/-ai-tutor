import sqlite3
import sys
import unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from guided_vocab_signals import recent_ratings,weak_rating,context_summary


class GuidedVocabularySignalTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory=sqlite3.Row
        self.now=datetime(2026,1,1,tzinfo=timezone.utc)
        self.exposed=self.now-timedelta(days=5)
        self.contract=SimpleNamespace(skills={
            "hello":SimpleNamespace(kind="lexical_sense"),
            "bye":SimpleNamespace(kind="lexical_sense"),
            "grammar":SimpleNamespace(kind="construction"),
        })

    def schema(self):
        from ui_vocabulary import SCHEMA
        self.db.executescript(SCHEMA)

    def rate(self,sense="hello",direction="recognition",rating="again",*,profile="p",at=None):
        self.db.execute("INSERT INTO ui_vocab_reviews(profile,sense,direction,rating,reviewed_at) VALUES (?,?,?,?,?)",
                        (profile,sense,direction,rating,(at or self.now).isoformat()))

    def ratings(self):
        return recent_ratings(self.db,"p",self.contract,self.now)

    def test_optional_ledger_and_only_matching_exposed_written_senses(self):
        self.assertEqual(self.ratings(),{})
        self.schema()
        self.rate()
        self.rate("bye",rating="hard")
        self.rate("grammar")
        self.rate("unknown")
        self.rate("hello",direction="production",profile="other")
        ratings=self.ratings()
        self.assertEqual(set(ratings),{("hello","recognition"),("bye","recognition")})
        self.assertTrue(weak_rating(ratings,"hello","written_reception",since=self.exposed))
        for mode in ("written_production","spoken_production","synthesized_listening","phonetic_rehearsal"):
            self.assertFalse(weak_rating(ratings,"hello",mode,since=self.exposed))
        self.assertEqual(context_summary(ratings,{"hello","bye"},"written_reception",{"hello":self.exposed}),
                         {"recent_lexical_self_report_difficulties":1})

    def test_newest_rating_resolves_only_self_report_and_ignores_stale_or_future(self):
        self.schema()
        self.rate(at=self.now-timedelta(days=31))
        self.rate("bye",at=self.now+timedelta(days=1))
        self.assertEqual(self.ratings(),{})
        self.rate(at=self.now-timedelta(days=2))
        self.rate(rating="good",at=self.now-timedelta(days=1))
        self.rate(direction="production",rating="hard")
        self.rate(rating="again",at=self.now-timedelta(days=3))
        ratings=self.ratings()
        self.assertFalse(weak_rating(ratings,"hello","written_reception",since=self.exposed))
        self.assertTrue(weak_rating(ratings,"hello","written_production",since=self.exposed))
        self.assertFalse(weak_rating(ratings,"hello","written_production",since=self.now+timedelta(seconds=1)))
        self.assertEqual(context_summary(ratings,{"hello"},"written_reception",{"hello":self.exposed}),{})
