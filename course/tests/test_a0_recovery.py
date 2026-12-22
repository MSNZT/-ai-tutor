"""Model-free recovery/ledger regressions; all ratings here are fixtures."""
import sys
import sqlite3
import tempfile
import unittest
from pathlib import Path
from datetime import datetime,timezone,timedelta
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

from a0_recovery import plan,valid_pair,RETRY_DELAY
from a0_assessment import report,public_summary,PRACTICE_ONLY
from grammar_diagnostics import MIN_DELAY,SCHEMA
from unified_diagnostics import UnifiedDiagnostic,UnifiedExposureStore,EVIDENCE_SCHEMA
from learning import PracticeCourse


class A0RecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog=UnifiedDiagnostic(ROOT,allow_draft=True)
        cls.phases=PracticeCourse(cls.catalog.package).trajectory["A0"]
        cls.oid=cls.phases[0]["outcomes"][0]

    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path=Path(temp.name)/"learner.sqlite"
        self.now=datetime(2026,1,1,tzinfo=timezone.utc)
        self.s=UnifiedExposureStore(self.path,self.catalog,clock=lambda:self.now,capabilities=("written_response",))

    def decision(self,stage,profile="p"):
        return plan(self.catalog,self.oid,stage,self.s.observation_snapshot(profile),self.now,MIN_DELAY)

    def start(self,stage,profile="p"):
        choice=self.decision(stage,profile)
        return self.s.present_a0_candidate(profile,self.oid,stage,expected_task=choice["task_id"])

    def record(self,attempt,rating="demonstrated",assisted=False,profile="p"):
        key=self.catalog.scorer_reference(attempt["task"]["id"])
        return self.s.record_text_evidence(profile,attempt["attempt_id"],response="PRIVATE_FIXTURE_RESPONSE",
            ratings=dict.fromkeys(key["dimensions"],rating),assisted=assisted,reviewer="fixture")

    def snapshot(self):
        progress={p["id"]:{"total_steps":1,"completed_steps":1,"deferred_steps":0,
                            "pending_tutor_reply":False} for p in self.phases}
        return report(self.s,"p",self.phases,progress)

    def test_inventory_stage_contract_and_privacy(self):
        count=0
        all_reserves=set()
        for o in self.catalog.package.outcomes():
            for stage in ("initial","delayed"):
                ids=self.catalog.stage_task_ids(o["id"],stage)
                base=self.catalog.public_task(ids[0])
                expected=2 if o["level"]=="A0" and o["id"] not in PRACTICE_ONLY else 1
                self.assertEqual(len(ids),expected)
                if expected==2:
                    count+=1
                    extra=self.catalog.public_task(ids[1])
                    self.assertNotIn(ids[1],all_reserves)
                    all_reserves.add(ids[1])
                    self.assertEqual(extra["requirements"],base["requirements"])
                    self.assertEqual(extra["assistance"],"none")
                    self.assertEqual(self.catalog.scorer_reference(ids[0])["dimensions"],
                                     self.catalog.scorer_reference(ids[1])["dimensions"])
                    self.assertNotEqual((extra["prompt"],extra["stimulus"]),(base["prompt"],base["stimulus"]))
                    self.assertNotIn("criterion",extra)
                    self.assertNotIn("base_task_id",extra)
        self.assertEqual(count,106)

    def test_initial_and_delayed_recovery_enforce_cooldown_and_new_retention_interval(self):
        first=self.start("initial")
        self.record(first,"partial")
        next_initial=self.decision("initial")
        self.assertEqual(next_initial["availability"],"retry_not_due")
        self.assertTrue(next_initial["retry"])
        self.assertEqual(self.decision("delayed")["availability"],"needs_fresh_initial")
        with self.assertRaisesRegex(ValueError,"recommendation"):
            self.start("initial")
        self.now+=RETRY_DELAY
        retry=self.start("initial")
        self.assertNotEqual(first["task"]["id"],retry["task"]["id"])
        self.assertTrue(retry["fresh_within_ledger"])
        with self.assertRaisesRegex(ValueError,"active diagnostic"):
            self.start("initial")
        resumed=self.s.resume_standalone("p",retry["attempt_id"])
        self.assertEqual(resumed["task"]["id"],retry["task"]["id"])
        self.assertFalse(resumed["fresh_within_ledger"])
        # This fixture represents closing the original, still-running worker.
        # A real resumed mobile session marks the response assisted.
        self.record(retry)
        self.assertEqual(self.decision("initial")["availability"],"closed")
        with self.assertRaisesRegex(ValueError,"recommendation"):
            self.start("delayed")
        self.now+=MIN_DELAY-timedelta(seconds=1)
        with self.assertRaisesRegex(ValueError,"recommendation"):
            self.start("delayed")
        self.now+=timedelta(seconds=1)
        delayed=self.start("delayed")
        self.record(delayed,"not_demonstrated")
        self.assertEqual(self.decision("delayed")["availability"],"retry_not_due")
        self.now+=RETRY_DELAY
        delayed_retry=self.start("delayed")
        self.assertNotEqual(delayed["task"]["id"],delayed_retry["task"]["id"])
        self.record(delayed_retry)
        obs=self.s.observation_snapshot("p")
        self.assertEqual(len(obs),4)
        self.assertTrue(valid_pair(obs[1],obs[3],MIN_DELAY))
        r=self.snapshot()
        self.assertTrue(next(x for x in r["outcomes"] if x["outcome_id"]==self.oid)["paired_candidate"])
        self.assertNotIn("PRIVATE_FIXTURE_RESPONSE",str(r))
        self.assertNotIn("recovery.en.a0.",str(public_summary(r)))
        self.assertEqual(self.s.observation_snapshot("other"),[])
        self.assertEqual(self.decision("initial","other")["task_id"],first["task"]["id"])
        # Reopening with the same bank preserves every observation.
        again=UnifiedExposureStore(self.path,self.catalog,clock=lambda:self.now)
        self.assertEqual(again.observation_snapshot("p"),obs)

    def test_legacy_delayed_before_recovered_initial_does_not_count(self):
        first=self.start("initial")
        self.record(first,"partial")
        self.now+=MIN_DELAY
        # The old, lower-level API allowed delayed observation after any
        # actual initial response. It must not be retroactively paired.
        old_delayed=self.s.present("p",self.oid,"delayed")
        self.record(old_delayed)
        retry=self.start("initial")
        self.record(retry)
        row=next(x for x in self.snapshot()["outcomes"] if x["outcome_id"]==self.oid)
        self.assertFalse(row["paired_candidate"])
        self.assertEqual(row["delayed"]["state"],"stale")
        self.assertTrue(row["delayed"]["fresh_check_required"])
        self.assertNotEqual(self.decision("delayed")["task_id"],old_delayed["task"]["id"])
        self.now+=MIN_DELAY
        recovered_delayed=self.start("delayed")
        self.record(recovered_delayed)
        row=next(x for x in self.snapshot()["outcomes"] if x["outcome_id"]==self.oid)
        self.assertTrue(row["paired_candidate"])

    def test_skip_assisted_exhaustion_and_no_replay(self):
        first=self.start("initial")
        self.s.skip_standalone("p",first["attempt_id"],assisted=False)
        self.now+=RETRY_DELAY
        retry=self.start("initial")
        self.record(retry,assisted=True)
        self.now+=RETRY_DELAY
        self.assertEqual(self.decision("initial")["availability"],"fresh_variant_exhausted")
        with self.assertRaisesRegex(ValueError,"recommendation"):
            self.s.present_a0_candidate("p",self.oid,"initial",expected_task=retry["task"]["id"])
        with self.assertRaisesRegex(ValueError,"already exposed"):
            self.s.present("p",self.oid,"initial")
        r=self.snapshot()
        self.assertEqual(r["totals"]["recovery_exhausted"],1)
        self.assertEqual(r["totals"]["paired_candidates"],0)
        self.assertFalse(r["exit_gate"]["ready_for_final_review"])
        self.assertEqual(r["recovery"]["exhausted_outcomes"],1)

    def test_old_schema_migrates_without_losing_form_or_dimension_links(self):
        path=self.path.with_name("legacy.sqlite")
        task=self.catalog.task_id(self.oid,"initial")
        now=self.now.isoformat()
        with sqlite3.connect(path) as db:
            db.executescript(SCHEMA.replace("UNIQUE(profile,task)","UNIQUE(profile,outcome,stage),UNIQUE(profile,task)"))
            db.executescript(EVIDENCE_SCHEMA)
            db.executemany("INSERT INTO meta VALUES (?,?)",
                [("version",self.catalog.version),("manifest_sha256",self.catalog.manifest_hash),("schema_version","1")])
            db.execute("INSERT INTO exposures VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                       ("old","p",self.oid,"initial",task,now,now,"partial",0,"fixture_dig","fixture"))
            db.execute("INSERT INTO unified_forms VALUES (?,?,?,?,?,?)",("f","p","fixture-form","complete",now,now))
            db.execute("INSERT INTO unified_form_items VALUES (?,?,?,?,?)",("f",1,self.oid,task,"old"))
            db.execute("INSERT INTO modality_observations VALUES (?,?,?,?)",("old","{}","{}",0))
        store=UnifiedExposureStore(path,self.catalog,clock=lambda:self.now)
        with store._connection() as db:
            self.assertEqual(db.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0],"1")
            self.assertEqual(db.execute("SELECT value FROM meta WHERE key='diagnostic_schema_version'").fetchone()[0],"2")
            self.assertEqual(db.execute("SELECT exposure_id FROM unified_form_items").fetchone()[0],"old")
            self.assertEqual(db.execute("SELECT exposure_id FROM modality_observations").fetchone()[0],"old")
            self.assertEqual(db.execute("SELECT response_sha256 FROM exposures").fetchone()[0],"fixture_dig")
        self.now+=RETRY_DELAY
        reserve=self.catalog.stage_task_ids(self.oid,"initial")[1]
        new=store.present_a0_candidate("p",self.oid,"initial",expected_task=reserve)
        self.assertEqual(new["task"]["id"],reserve)
        self.assertEqual(len(store.observation_snapshot("p")),2)
        with self.assertRaisesRegex(ValueError,"active diagnostic"):
            store.present_a0_candidate("p",self.oid,"initial",expected_task=reserve)

if __name__=="__main__":
    unittest.main()
