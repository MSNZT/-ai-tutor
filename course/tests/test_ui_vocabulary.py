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
    def test_self_review_reveal_required_and_no_mastery(self):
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
            with self.assertRaises(ValueError):action(db,ROOT,"rate",token=token,rating="good",**kw)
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
