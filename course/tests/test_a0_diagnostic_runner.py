"""Model-free contract tests. Provider output below is a synthetic fixture."""
import json
import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

from a0_diagnostic_runner import grade,ACTION_OPTIONS,CONTRASTS,SPELLING,NUMBERS,WRITTEN_SEQUENCES,task_requires_model
from provider_selection import ClosedDiagnosticProvider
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
        tid="delayed.en.a0.phonology.01.o02.v1"
        self.assertIn("A — come; B — home",self.catalog.public_task(tid)["prompt"])
        self.assertEqual(self.catalog.scorer_reference(tid)["criterion"].split(".")[0],"B / home")
        for answer,expected in (("B","demonstrated"),("home","demonstrated"),
                                ("A","not_demonstrated"),("come","not_demonstrated"),
                                ("name","ungraded")):
            with self.subTest(answer=answer):
                row=grade(self.catalog,tid,answer,self.never_model)
                self.assertEqual(set(row["ratings"].values()),{expected})
                self.assertEqual(row["method"],"local_discrimination")

    def test_exact_name_number_and_not_substring(self):
        for tid,response in (("exam.a0b.listening","L-I-A-M"),("exam.a0a.listening","12, 40, 93")):
            self.assertEqual(set(grade(self.catalog,tid,response,self.never_model)["ratings"].values()),{"demonstrated"})
        for response in ("12 40 93 99","-12 40 93"):
            result=grade(self.catalog,"exam.a0a.listening",response,self.never_model)
            self.assertEqual(set(result["ratings"].values()),{"ungraded"})

    def test_closed_tasks_never_fall_back_even_when_answer_is_wrong(self):
        for tid,answer in SPELLING.items():
            with self.subTest(tid=tid):
                self.assertFalse(task_requires_model(tid))
                self.assertEqual(set(grade(self.catalog,tid,"-".join(answer.upper()),self.never_model)["ratings"].values()),{"demonstrated"})
                self.assertEqual(set(grade(self.catalog,tid,"Z",self.never_model)["ratings"].values()),{"not_demonstrated"})
                self.assertEqual(set(grade(self.catalog,tid,answer+" 1",self.never_model)["ratings"].values()),{"ungraded"})
        for tid,answer in NUMBERS.items():
            with self.subTest(tid=tid):
                self.assertFalse(task_requires_model(tid))
                correct=", ".join(map(str,answer))
                for response,expected in ((correct,"demonstrated"),(f"{answer[0]} 0 0","partial"),
                                          ("0 0 0","not_demonstrated"),("-"+correct,"ungraded"),
                                          (correct+" 99","ungraded")):
                    self.assertEqual(set(grade(self.catalog,tid,response,self.never_model)["ratings"].values()),{expected})
        for tid in (*ACTION_OPTIONS,*CONTRASTS):
            self.assertFalse(task_requires_model(tid))
        self.assertTrue(task_requires_model("delayed.en.a0.grammar.01.o01.v1"))
        self.assertTrue(task_requires_model("checkpoint.en.a0.listening.02.o01.v1"))
        self.assertTrue(task_requires_model("unknown"))

    def test_written_sequence_keys_and_alternatives(self):
        for tid,answer in WRITTEN_SEQUENCES.items():
            with self.subTest(tid=tid):
                self.assertFalse(task_requires_model(tid))
                # Catch drift between this deterministic key and the authored rubric.
                criterion=self.catalog.scorer_reference(tid)["criterion"].split(".")[0]
                self.assertEqual(tuple(criterion.replace(","," ").replace(";"," ").casefold().split()),answer)
                for response,expected in ((" / ".join(answer).upper(),"demonstrated"),
                                          (" ".join((*answer[:-1],"x")),"partial"),
                                          (" ".join(["x"]*len(answer)),"not_demonstrated"),
                                          (" ".join(answer)+" extra","ungraded")):
                    self.assertEqual(set(grade(self.catalog,tid,response,self.never_model)["ratings"].values()),{expected})
                if ".grammar.04.o02." in tid:
                    response=", ".join("two "+word for word in answer)
                    self.assertEqual(set(grade(self.catalog,tid,response,self.never_model)["ratings"].values()),{"demonstrated"})

    def test_closed_provider_cannot_even_initialize_transport(self):
        provider=ClosedDiagnosticProvider()
        with self.assertRaises(RuntimeError):
            provider.evaluate("system","user",{})
        self.assertEqual(provider.request_counts(),{"local":0,"deepseek":0})
        self.assertIsNone(provider.usage())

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

    def test_heard_form_completeness_guard_and_trusted_source(self):
        tid="exam.a0a.integration"
        response="First name: Anna; Last name: Hill; Country: Germany"
        def overcredit(system,user,schema):
            payload=json.loads(user)
            self.assertEqual(payload["learner_response"],response)
            self.assertEqual(payload["reference_audio_text"],self.catalog.examiner_audio_script(tid))
            self.assertIn("A-N-N-A.",payload["reference_audio_text"])
            self.assertIn("запрещает demonstrated по source_fidelity",system)
            self.assertIn("НЕПРЕРЫВНЫЙ дословный фрагмент",system)
            self.assertNotIn("modality_evidence",schema["required"])
            row={"verdict":"correct","target":"demonstrated","evidence":response,
                 "feedback_ru":"Верно.","correction":""}
            return json.dumps({"source_fidelity":row,"task_fulfilment":{
                **row,"verdict":"partially_correct","target":"partial",
                "feedback_ru":"Не указан город."}})
        result=grade(self.catalog,tid,response,overcredit)
        self.assertEqual(result["model_ratings"],{
            "task_fulfilment":"partial","source_fidelity":"demonstrated"})
        self.assertEqual(result["ratings"],{
            "task_fulfilment":"partial","source_fidelity":"partial",
            "modality_evidence":"demonstrated"})
        self.assertEqual(result["guard_adjustments"],[
            {"rule":"exact_heard_form_requires_all_fields","dimension":"source_fidelity",
             "before":"demonstrated","after":"partial"}])
        self.assertNotIn("reference_audio_text",self.catalog.public_task(tid))

    def test_heard_form_guard_does_not_infer_facts_or_change_other_rubrics(self):
        from a0_diagnostic_runner import heard_form_completeness
        for tid in ("exam.a0a.integration","delayed.en.a0.integration.01.o02.v1",
                    "recovery.en.a0.integration.01.o02.initial.v1",
                    "recovery.en.a0.integration.01.o02.delayed.v1"):
            task=self.catalog.public_task(tid)
            for fulfilment,expected in (("demonstrated","demonstrated"),("partial","partial"),
                                       ("not_demonstrated","ungraded"),("ungraded","ungraded")):
                with self.subTest(tid=tid,fulfilment=fulfilment):
                    ratings={"task_fulfilment":fulfilment,"source_fidelity":"demonstrated"}
                    guarded,adjustments=heard_form_completeness(task,ratings)
                    self.assertEqual(guarded["source_fidelity"],expected)
                    self.assertEqual(guarded["task_fulfilment"],fulfilment)
                    self.assertEqual(bool(adjustments),expected!="demonstrated")
                    self.assertEqual(ratings["source_fidelity"],"demonstrated")
            ratings={"task_fulfilment":"demonstrated","source_fidelity":"partial"}
            self.assertEqual(heard_form_completeness(task,ratings),(ratings,[]))
        other=self.catalog.public_task("exam.a0b.integration")
        ratings={"task_fulfilment":"partial","source_fidelity":"demonstrated"}
        self.assertEqual(heard_form_completeness(other,ratings),(ratings,[]))

    def test_spoken_production_never_graded_from_transcript(self):
        with self.assertRaises(ValueError):
            grade(self.catalog,"checkpoint.en.a0.phonology.02.o02.v1","teeth vest seat",self.never_model)


if __name__=="__main__":
    unittest.main()
