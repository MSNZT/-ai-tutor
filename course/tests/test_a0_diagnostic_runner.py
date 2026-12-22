"""Model-free contract tests. Provider output below is a synthetic fixture."""
import json
import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

from a0_diagnostic_runner import grade,ACTION_OPTIONS
from unified_diagnostics import UnifiedDiagnostic


class A0DiagnosticGraderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog=UnifiedDiagnostic(ROOT,allow_draft=True)

    def never_model(self,*args):
        self.fail("Closed check must not call model")

    def test_action_and_receptive_contrasts(self):
        for tid,(_,correct) in ACTION_OPTIONS.items():
            self.assertEqual(set(grade(self.catalog,tid,correct,self.never_model)["ratings"].values()),{"demonstrated"})
            self.assertEqual(set(grade(self.catalog,tid,(correct+1)%3,self.never_model)["ratings"].values()),{"not_demonstrated"})
            with self.assertRaises(ValueError):
                grade(self.catalog,tid,"B",self.never_model)
        tid="checkpoint.en.a0.phonology.02.o01.v1"
        result=grade(self.catalog,tid,"teethe, west, ship",self.never_model)
        self.assertEqual(set(result["ratings"].values()),{"demonstrated"})
        self.assertEqual(result["method"],"local_discrimination")
        self.assertEqual(set(grade(self.catalog,tid,"teeth, west, ship",self.never_model)["ratings"].values()),{"partial"})
        self.assertEqual(set(grade(self.catalog,tid,"something else",self.never_model)["ratings"].values()),{"ungraded"})
        self.assertEqual(set(grade(self.catalog,"delayed.en.a0.phonology.01.o02.v1","B",self.never_model)["ratings"].values()),{"demonstrated"})

    def test_exact_name_number_and_not_substring(self):
        for tid,response in (("exam.a0b.listening","L-I-A-M"),("exam.a0a.listening","12, 40, 93")):
            self.assertEqual(set(grade(self.catalog,tid,response,self.never_model)["ratings"].values()),{"demonstrated"})
        for response in ("12 40 93 99","-12 40 93"):
            result=grade(self.catalog,"exam.a0a.listening",response,lambda *_:"{}")
            self.assertEqual(set(result["ratings"].values()),{"ungraded"})

    def test_strict_dimension_contract_and_real_evidence_quote(self):
        tid="delayed.en.a0.grammar.01.o01.v1"
        response="I like tea. They work."
        def fixture(system,user,schema):
            payload=json.loads(user)
            self.assertEqual(payload["learner_response"],response)
            self.assertIn("criterion",payload)
            row={"verdict":"correct","target":"demonstrated","evidence":response,
                 "feedback_ru":"Верно.","correction":""}
            return json.dumps(dict.fromkeys(schema["required"],row))
        result=grade(self.catalog,tid,response,fixture)
        self.assertEqual(set(result["ratings"].values()),{"demonstrated"})
        self.assertEqual(result["method"],"model_uncalibrated")
        self.assertNotIn(response,str(result))
        def fake_quote(system,user,schema):
            row={"verdict":"correct","target":"demonstrated","evidence":"invented quote",
                 "feedback_ru":"Верно.","correction":""}
            return json.dumps(dict.fromkeys(schema["required"],row))
        self.assertEqual(set(grade(self.catalog,tid,response,fake_quote)["ratings"].values()),{"ungraded"})
        for malformed in ("{}",'{"x":1,"x":2}',"not json"):
            self.assertEqual(set(grade(self.catalog,tid,response,lambda *_:malformed)["ratings"].values()),{"ungraded"})

    def test_spoken_production_never_graded_from_transcript(self):
        with self.assertRaises(ValueError):
            grade(self.catalog,"checkpoint.en.a0.phonology.02.o02.v1","teeth vest seat",self.never_model)


if __name__=="__main__":
    unittest.main()
