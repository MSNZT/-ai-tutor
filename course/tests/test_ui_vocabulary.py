import sys
import tempfile
import unittest
from datetime import datetime,timezone,timedelta
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from ui_catalog import public_dashboard,change_profile
from ui_vocabulary import action,export_tsv
from course_session import CourseSession

class VocabularyUITests(unittest.TestCase):
    def test_self_review_and_no_mastery(self):
        try:import fsrs
        except ImportError:self.skipTest("Optional pinned FSRS dependency")
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"p.sqlite"
            profile=change_profile(db,ROOT,"create",name="Learner",level="A0")["profile"]
            session=CourseSession(db,ROOT,allow_draft=True)
            p=session.guided_planner(profile)
            self.assertTrue(p.observe("greetings.01",transcript="hello",confirmed=True))
            data=public_dashboard(db,ROOT)
            self.assertTrue(data["vocabulary"])
            now=datetime.now(timezone.utc)+timedelta(seconds=5)
            kw={"expected":profile,"clock":lambda:now}
            a=action(db,ROOT,"next",**kw)
            self.assertIsNone(a["card"]["answer"])
            token=a["card"]["id"]
            self.assertEqual(action(db,ROOT,"next",**kw)["card"]["id"],token)
            with self.assertRaises(ValueError):action(db,ROOT,"rate",token=token,rating="hard",**kw)
            a=action(db,ROOT,"reveal",token=token,**kw)
            self.assertTrue(a["card"]["revealed"])
            self.assertTrue(a["card"]["answer"])
            b=action(db,ROOT,"rate",token=token,rating="good",**kw)
            self.assertNotEqual(b["card"]["id"] if b["card"] else None,token)
            self.assertEqual(p.completed(),{"greetings.01"})
            self.assertEqual(session.practice.history(profile),[])
            export=action(db,ROOT,"export",**kw)
            self.assertIn("hello",export["tsv"].lower())
            change_profile(db,ROOT,"delete",profile_id=profile)
            with session.practice._connection() as con:
                self.assertEqual(con.execute("SELECT count(*) FROM ui_vocab_reviews").fetchone()[0],0)
    def test_tsv_preserves_tabular_text(self):
        result=export_tsv([{"expression":"hello","translation":"привет"}])
        self.assertIn("hello\tпривет\n",result)

    def test_skip_both_directions_and_rate_without_reveal(self):
        try:import fsrs
        except ImportError:self.skipTest("Optional pinned FSRS dependency")
        from contextlib import contextmanager,closing
        import sqlite3
        from types import SimpleNamespace
        from unittest.mock import Mock,patch
        class Store:
            def __init__(self,path):self.path=path
            @contextmanager
            def _connection(self):
                with closing(sqlite3.connect(self.path)) as con:
                    con.row_factory=sqlite3.Row
                    with con:yield con
            _transaction=_connection
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"p.sqlite"
            store=Store(db)
            now=datetime(2026,1,1,tzinfo=timezone.utc)
            words=[{"id":i,"expression":x,"translation":y,"introduced_at":now.isoformat()}
                   for i,x,y in (("a","hello","привет"),("b","bye","пока"))]
            guard=Mock()
            with patch("ui_vocabulary.open_session",return_value=SimpleNamespace(practice=store,require_mobile_a0_check_closed=guard)), \
                 patch("ui_vocabulary.active_profile",return_value="p"), \
                 patch("ui_vocabulary.vocabulary_for_session",return_value=words):
                kw={"expected":"p","clock":lambda:now}
                a=action(db,ROOT,"next",**kw)
                guard.assert_called_once_with("p")
                self.assertIn(a["card"]["prompt"],("hello","привет"))
                b=action(db,ROOT,"skip",token=a["card"]["id"],**kw)
                self.assertIn(b["card"]["prompt"],("bye","пока"))
                self.assertEqual(action(db,ROOT,"next",**kw)["card"]["id"],b["card"]["id"])
                with store._connection() as con:
                    self.assertEqual(con.execute("SELECT COUNT(*) FROM ui_vocab_reviews").fetchone()[0],0)
                c=action(db,ROOT,"rate",token=b["card"]["id"],rating="again",**kw)
                self.assertEqual(c["last_review"],{"expression":"bye","translation":"пока"})
                self.assertIsNone(c["card"])
                now+=timedelta(minutes=11)
                self.assertIsNotNone(action(db,ROOT,"next",**kw)["card"])
