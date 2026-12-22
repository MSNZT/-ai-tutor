"""A1 explained lexical exposure: not productive mastery."""
import sys
import tempfile
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from course_session import CourseSession
from guided_vocabulary import load_vocabulary,vocabulary_snapshot
from ui_catalog import public_dashboard
from guided_test_fixtures import create_ui_profile

class A1VocabularyTests(unittest.TestCase):
    def test_only_acknowledged_explanations_enter_profile_vocabulary(self):
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"test.sqlite"
            session=CourseSession(db,ROOT,allow_draft=True)
            profile=create_ui_profile(session)
            planner=session.guided_planner(profile,"A1","a1.phase.01")
            self.assertEqual(public_dashboard(db,ROOT,level="A1")["vocabulary"],[])
            self.assertTrue(planner.observe("a1_routine.01",transcript="continue",confirmed=True,source="acknowledgement"))
            words=public_dashboard(db,ROOT,level="A1")["vocabulary"]
            self.assertEqual({w["expression"] for w in words},{"get up","have breakfast","go to work"})
            snap=vocabulary_snapshot(planner.plan,planner.observations(),load_vocabulary(session.practice.course))
            self.assertTrue(all(not r["independent_mastery"] for r in snap))
            self.assertEqual(public_dashboard(db,ROOT,level="A0")["vocabulary"],words)
            self.assertEqual(session.practice.history(profile),[])
