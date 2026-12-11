import sys
import tempfile
import unittest
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse,PracticeStore
from trajectory import load_trajectory
from validate import load,read

class TrajectoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
    def test_exact_coverage(self):
        phases=[p for ps in self.c.trajectory.values() for p in ps]
        ids=[oid for p in phases for oid in p["outcomes"]]
        self.assertEqual(len(phases),24)
        self.assertEqual(len(ids),371)
        self.assertEqual(set(ids),{o["id"] for o in self.c.package.outcomes()})
    def test_exercise_queue_has_stable_catalogue_order_not_card_rotation(self):
        with tempfile.TemporaryDirectory() as d:
            now=datetime(2026,1,1,tzinfo=timezone.utc)
            s=PracticeStore(Path(d)/"p.sqlite",self.c,clock=lambda:now)
            a=s.plan_session("p","A0",started_at=now)
            self.assertEqual(a["outcome_id"],"en.a0.lexis.01.o01")
            self.assertEqual(a["trajectory_phase"],"a0.phase.01")
            s.mark_taught("p",a["target"])
            for _ in self.c.targets[a["target"]]["tasks"]:
                p=s.present("p",a["target"])
                s.record("p",p["attempt_id"],response="fixture",rating="demonstrated",assisted=False,reviewer="fixture",notes="fixture")
            b=s.plan_session("p","A0",started_at=now)
            self.assertEqual(b["outcome_id"],a["outcome_id"])
            self.assertNotEqual(b["target"],a["target"])
            self.assertEqual(b["planning_mode"],"exercise_queue")
            self.assertEqual(b["trajectory_phase"],"a0.phase.01")
            self.assertEqual(s.plan_session("other","A0",started_at=now)["outcome_id"],a["outcome_id"])
            self.assertEqual(s.plan_session("other","A0","grammar",started_at=now)["outcome_id"],"en.a0.grammar.01.o01")
    def test_hash_rejected(self):
        m=load(ROOT,"manifest.json")
        m["trajectory"]["sha256"]="0"*64
        with self.assertRaisesRegex(ValueError,"hash mismatch"):
            load_trajectory(ROOT,m,self.c.package.outcomes(),read)
