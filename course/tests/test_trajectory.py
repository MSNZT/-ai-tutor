import json
import sys
import tempfile
import unittest
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse,PracticeStore
from trajectory import DEPENDENCY_REVIEW_PATH, dependency_chronology, load_trajectory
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

    def test_chronology_audit_distinguishes_recommendations_and_bank_links(self):
        from curriculum_audit import chronology
        report=chronology(self.c)
        self.assertEqual(report["phase_count"],24)
        self.assertEqual(report["outcome_count"],371)
        self.assertEqual(report["dependency_edges"]["recommended"],256)
        self.assertEqual(len(report["recommended_order_warnings"]),35)
        self.assertEqual(len(report["reviewed_reverse_recommendations"]),35)
        self.assertEqual(report["unreviewed_reverse_recommendations"],[])
        self.assertEqual(report["hard_order_violations"],[])
        self.assertEqual(sum(p["outcomes"] for p in report["phases"]),371)
        first,second,third=report["phases"][:3]
        self.assertEqual((first["guided_lessons"],first["guided_steps"]),(10,71))
        self.assertEqual((second["guided_lessons"],second["guided_steps"]),(39,260))
        self.assertEqual(second["guided_mapped_outcomes"],21)
        self.assertEqual(len(second["explicit_bank_case_links"]),3)
        self.assertGreater(third["bank_tasks"],0)
        self.assertEqual((third["guided_lessons"],third["guided_steps"]),(27,208))
        self.assertEqual(third["guided_mapped_outcomes"],15)
        self.assertGreater(sum(p["bank_tasks"] for p in report["phases"]),1000)

    def test_a0_integration_has_concrete_recommended_skills_without_mastery_lock(self):
        dialog=self.c.package.outcome("en.a0.integration.01.o01")["policy"]
        form=self.c.package.outcome("en.a0.integration.01.o02")["policy"]
        self.assertIn("en.a0.speaking.01.o03",dialog["recommended_prior_outcomes"])
        self.assertIn("en.a0.listening.02.o02",dialog["recommended_prior_outcomes"])
        self.assertIn("en.a0.writing.01.o01",form["recommended_prior_outcomes"])
        self.assertIn("en.a0.listening.01.o01",form["recommended_prior_outcomes"])
        self.assertEqual(dialog["hard_prerequisites"],[])
        self.assertEqual(form["hard_prerequisites"],[])

    def test_reverse_reviews_cannot_mask_hard_edges_or_reuse_stale_pairs(self):
        policy={o["id"]:self.c.package.outcome(o["id"])["policy"] for o in self.c.package.outcomes()}
        review=load(ROOT,DEPENDENCY_REVIEW_PATH)
        first=review["reviews"][0]
        outcome,prior=first["outcome"],first["prior"]
        policy[outcome]["hard_prerequisites"]=[prior]
        report=dependency_chronology(ROOT,self.c.trajectory,policy,read)
        self.assertEqual([(r["prior"],r["outcome"]) for r in report["hard_order_violations"]],
                         [(prior,outcome)])
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            path=root/DEPENDENCY_REVIEW_PATH
            path.parent.mkdir()
            review["reviews"].pop(0)
            path.write_text(json.dumps(review))
            report=dependency_chronology(root,self.c.trajectory,policy,read)
            self.assertEqual(len(report["unreviewed_reverse_recommendations"]),1)
            review["reviews"].append(dict(first,outcome=prior,prior=outcome))
            path.write_text(json.dumps(review))
            with self.assertRaisesRegex(ValueError,"Stale or duplicate"):
                dependency_chronology(root,self.c.trajectory,policy,read)
