import sys
import tempfile
import unittest
from pathlib import Path
from datetime import datetime,timezone,timedelta
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from grammar_diagnostics import TextDiagnostic,ReadingWritingDiagnostic,ExposureStore

class ReadingWritingDiagnosticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d=ReadingWritingDiagnostic(ROOT,allow_draft=True)
    def test_coverage_and_contexts(self):
        self.assertEqual(self.d.coverage(),{"initial":51,"paired":51,"status":"draft_not_calibrated"})
        self.assertEqual(self.d.blocked_outcomes(),{})
        for domain,n in (("reading",31),("writing",20)):
            outcomes=self.d.package.outcomes(domain=domain)
            self.assertEqual(len(outcomes),n)
            for o in outcomes:
                first=self.d.public_task(self.d.task_id(o["id"],"initial"))
                second=self.d.public_task(self.d.task_id(o["id"],"delayed"))
                self.assertNotEqual(first["stimulus"],second["stimulus"])
                self.assertTrue(second["stimulus"])
                self.assertNotIn("criterion",second)
                self.assertEqual(self.d.scorer_reference(second["id"])["outcome_id"],o["id"])
    def test_shared_written_domains(self):
        d=TextDiagnostic(ROOT,allow_draft=True)
        with tempfile.TemporaryDirectory() as tmp:
            now=datetime(2026,1,1,tzinfo=timezone.utc)
            store=ExposureStore(Path(tmp)/"db.sqlite",d,clock=lambda:now)
            oid="en.b2.reading.01.o01"
            first=store.present("learner",oid,"initial")
            with self.assertRaisesRegex(ValueError,"active diagnostic"):
                store.present("learner","en.c1.writing.01.o01","initial")
            store.record("learner",first["attempt_id"],response="fixture response",rating="partial",assisted=False,reviewer="fixture")
            now+=timedelta(days=7)
            second=store.present("learner",oid,"delayed")
            self.assertEqual(second["task"]["domain"],"reading")
            self.assertTrue(second["fresh_within_ledger"])
            self.assertNotIn("criterion",second["task"])
            store.abandon("learner",second["attempt_id"])

    def test_generic_instruction_with_new_source_is_valid(self):
        oid="en.a0.reading.02.o01"
        initial=self.d.public_task(self.d.task_id(oid,"initial"))
        delayed=self.d.public_task(self.d.task_id(oid,"delayed"))
        self.assertNotEqual(initial["stimulus"],delayed["stimulus"])
        self.assertTrue(delayed["prompt"])
