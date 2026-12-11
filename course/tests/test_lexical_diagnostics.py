import sys
import tempfile
import unittest
from pathlib import Path
from datetime import datetime,timezone,timedelta
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from grammar_diagnostics import TextDiagnostic,LexicalDiagnostic,ExposureStore

class LexicalDiagnosticsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d=TextDiagnostic(ROOT,allow_draft=True)
    def test_coverage_and_real_audio_boundary(self):
        self.assertEqual(self.d.coverage(),{"initial":263,"paired":263,"status":"draft_not_calibrated"})
        blocked=self.d.blocked_outcomes()
        self.assertEqual(len(blocked),108)
        self.assertEqual({k:v for k,v in blocked.items() if ".lexis." in k},{"en.a2.lexis.03.o03":"hear","en.b1.lexis.03.o02":"hear"})
        for oid in self.d.blocked_outcomes():
            with self.assertRaisesRegex(ValueError,"text substitution not permitted"):
                self.d.task_id(oid,"initial")
        lex=LexicalDiagnostic(ROOT,allow_draft=True)
        self.assertEqual(lex.coverage()["paired"],55)
        for o in lex.package.outcomes(domain="lexis"):
            oid=o["id"]
            if oid in lex.blocked_outcomes():
                continue
            t=lex.public_task(lex.task_id(oid,"delayed"))
            self.assertNotIn("criterion",t)
            self.assertEqual(lex.scorer_reference(t["id"])["dimensions"],["target_sense","appropriateness"])
    def test_shared_exposure_ledger_across_domains(self):
        with tempfile.TemporaryDirectory() as d:
            now=datetime(2026,1,1,tzinfo=timezone.utc)
            store=ExposureStore(Path(d)/"ledger.sqlite",self.d,clock=lambda:now)
            lex="en.a0.lexis.01.o01"
            grammar="en.a0.grammar.01.o01"
            a=store.present("p",lex,"initial")
            with self.assertRaisesRegex(ValueError,"active diagnostic"):
                store.present("p",grammar,"initial")
            store.record("p",a["attempt_id"],response="Hi! Bye!",rating="demonstrated",assisted=False,reviewer="fixture")
            b=store.present("p",grammar,"initial")
            store.abandon("p",b["attempt_id"])
            now+=timedelta(days=7)
            c=store.present("p",lex,"delayed")
            self.assertTrue(c["fresh_within_ledger"])
            self.assertEqual(c["task"]["domain"],"lexis")
            self.assertNotIn("criterion",c["task"])
            store.abandon("p",c["attempt_id"])
            with self.assertRaisesRegex(ValueError,"already exposed"):
                store.present("p",lex,"delayed")
