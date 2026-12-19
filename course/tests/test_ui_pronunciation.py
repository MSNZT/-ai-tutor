import sqlite3
import sys
import unittest
from datetime import datetime,timezone,timedelta
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from course.ui_pronunciation import SCHEMA,UNITS,apply

class PronunciationPracticeTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.db.executescript(SCHEMA)
        self.now=datetime(2026,1,1,tzinfo=timezone.utc)
        self.unit=UNITS[0]["id"]
    def tearDown(self):
        self.db.close()
    def call(self,kind,profile="a",**kw):
        return apply(self.db,profile,kind,clock=lambda:self.now,**kw)
    def test_catalog_is_not_acoustic_or_course_grade(self):
        result=self.call("catalog")
        self.assertEqual(len(result["units"]),len({u["id"] for u in UNITS}))
        self.assertFalse(result["affects_main_course"])
        self.assertFalse(result["acoustic_scoring"])
        self.assertTrue(all(not u["listening_quiz_ready"] for u in result["units"]))
        self.assertEqual(result["practice_count"],0)
    def test_any_level_can_be_started_and_repeated(self):
        x=self.call("start",unit_id=UNITS[-1]["id"])
        token=x["pending"]["token"]
        self.assertEqual(self.call("start",unit_id=UNITS[-1]["id"])["pending"]["token"],token)
        self.assertEqual(self.call("complete",token=token)["practice_count"],1)
        with self.assertRaises(ValueError):
            self.call("complete",token=token)
    def test_profiles_and_skip(self):
        token=self.call("start",unit_id=self.unit)["pending"]["token"]
        with self.assertRaises(ValueError):
            self.call("complete",profile="b",token=token)
        self.assertEqual(self.call("skip",token=token)["practice_count"],0)
        self.assertEqual(self.call("catalog",profile="b")["practice_count"],0)
    def test_settings_and_spacing(self):
        self.assertEqual(self.call("settings",mode="manual")["mode"],"manual")
        self.assertEqual(self.call("catalog",profile="b")["mode"],"after_lesson")
        token=self.call("start",unit_id=self.unit)["pending"]["token"]
        self.call("complete",token=token)
        self.now+=timedelta(days=2)
        result=self.call("catalog")
        self.assertEqual(result["recommended_unit"],self.unit)
        self.assertTrue(result["units"][0]["review_due"])
    def test_stale_token_cannot_mark_new_unit(self):
        token=self.call("start",unit_id=self.unit)["pending"]["token"]
        newer=self.call("start",unit_id=UNITS[1]["id"])["pending"]["token"]
        with self.assertRaises(ValueError):
            self.call("complete",token=token)
        self.assertEqual(self.call("complete",token=newer)["practice_count"],1)
if __name__=="__main__":
    unittest.main()
