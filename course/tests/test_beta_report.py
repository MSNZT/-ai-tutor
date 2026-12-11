import sys
import json
import tempfile
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse
from beta_report import BetaReport

class BetaReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
    def test_only_bounded_metadata_logged(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"report.jsonl"
            r=BetaReport(path,self.course,"A0","a0.phase.01",db=Path(d)/"p.sqlite")
            secret="private learner response"
            tid="task.en.a0.speaking.01.o01.case.1"
            self.assertEqual(r.measure("provider",lambda:secret,task_id=tid,provider="deepseek:deepseek-flash"),secret)
            def fail():
                raise RuntimeError(secret)
            with self.assertRaises(RuntimeError):
                r.measure("stt",fail,task_id=tid)
            r.event("present","presented",task_id=tid,repeated=False)
            r.event("voice_attempt","recorded",task_id=tid,rating="ungraded",assisted=False)
            r.close()
            raw=path.read_text()
            self.assertNotIn(secret,raw)
            rows=[json.loads(line) for line in raw.splitlines()]
            self.assertEqual(rows[0]["phase"],"a0.phase.01")
            self.assertEqual(rows[1]["provider"],"deepseek:deepseek-flash")
            self.assertEqual(rows[2]["status"],"error")
            self.assertEqual(rows[-1]["rating"],"ungraded")
            self.assertTrue(all(x["duration_ms"]>=0 for x in rows[1:3]))
            self.assertEqual(path.stat().st_mode&0o777,0o600)
            with self.assertRaises(FileExistsError):
                BetaReport(path,self.course,"A0",None,db=Path(d)/"p.sqlite")
    def test_no_database_collision_or_free_text_event(self):
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"db.sqlite"
            with self.assertRaises(ValueError):
                BetaReport(db,self.course,"A0",None,db=db)
            r=BetaReport(Path(d)/"report.jsonl",self.course,"A0",None,db=db)
            try:
                with self.assertRaises(ValueError):
                    r.event("provider","ok",provider="api key secret")
                with self.assertRaises(ValueError):
                    r.event("custom", "ok")
            finally:
                r.close()
