"""Model-free regressions for Flash-only shadow review."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import a0_judge_calibration as calibration
import a0_judge_flash_review as review


def fixture(evidence,verdict="correct",target="demonstrated",correction=""):
    return {"verdict":verdict,"target":target,"evidence":evidence,
            "feedback_ru":"Проверка фикстуры.","correction":correction}


class FlashReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog=calibration.UnifiedDiagnostic(ROOT,allow_draft=True)
        cls.panel=calibration.load_panel(cls.catalog)
        cls.reserve=calibration.load_panel(cls.catalog,calibration.SPOKEN_RESERVE_PANEL,
                                          spoken_reserve=True)
        cls.positive=next(c for c in cls.panel["cases"] if
                          c["id"]=="delayed.en.a0.speaking.02.o02.v1#correct")
        cls.negative=next(c for c in cls.reserve["cases"] if
                          c["id"]=="recovery.en.a0.speaking.02.o02.initial.v1#form_error")

    def baseline_row(self,case):
        def evaluate(system,user,schema):
            response=case["response"][0]
            rows={d:fixture(response) for d in schema["required"]}
            rows["language_control"]=fixture(response,"partially_correct","partial")
            return json.dumps(rows)
        return calibration.run_case(self.catalog,case,evaluate)

    def test_selects_without_gold_labels_and_excludes_guards_and_invalid(self):
        for case in (self.positive,self.negative):
            row=self.baseline_row(case)
            self.assertEqual(review.disputed_dimension(row),"language_control")
            self.assertEqual(review.disputed_dimension({**row,"kind":"wrong",
                "must_not_demonstrate":["language_control"]}),"language_control")
            self.assertIsNone(review.disputed_dimension({**row,"status":"invalid_output"}))
            self.assertIsNone(review.disputed_dimension({**row,"guard_adjustments":[{"rule":"echo"}]}))
            self.assertIsNone(review.disputed_dimension({**row,"runtime_ratings":{
                **row["runtime_ratings"],"coherence":"partial"}}))

    def test_focused_request_preserves_context_without_previous_grade_or_gold(self):
        case=self.positive
        original=review.capture_original(self.catalog,case)
        old=json.loads(original["user"])
        req=review.focused_request(original,"language_control")
        payload=json.loads(req["user"])
        self.assertEqual(payload["dimensions"],["language_control"])
        self.assertEqual(payload["review_dimension"],"language_control")
        for field in ("prompt","stimulus","criterion","outcome_statement","turns","communication_scope"):
            self.assertEqual(payload[field],old[field])
        self.assertNotIn("must_not_demonstrate",payload)
        self.assertNotIn("baseline_ratings",payload)
        self.assertEqual(req["schema"]["required"],["language_control"])
        with self.assertRaises(ValueError):
            review.focused_request(original,"invented")

    def item(self,case):
        row=self.baseline_row(case)
        original=review.capture_original(self.catalog,case)
        return {"case":case,"outcome_id":row["outcome_id"],"dimension":"language_control",
                "baseline_ratings":row["runtime_ratings"],
                "original_request_sha256":calibration.sha(original),
                "request":review.focused_request(original,"language_control")}

    def test_shadow_counts_recovery_and_wrong_promotion_without_app_grade(self):
        for case,expected in ((self.positive,"recovered_positive"),(self.negative,"wrong_promotion")):
            item=self.item(case)
            def evaluate(system,user,schema):
                self.assertEqual(schema["required"],["language_control"])
                return json.dumps({"language_control":fixture(case["response"][0])})
            result=review.evaluate_candidate(item,evaluate)
            self.assertEqual(result["decision"],expected)
            self.assertTrue(result["review_valid"])
            self.assertNotIn("ratings",result)
            self.assertNotIn("runtime_ratings",result)
        real_wrong=self.item(self.negative)
        def evaluate(system,user,schema):
            return json.dumps({"language_control":fixture(self.negative["response"][0],
                              "partially_correct","partial","I don't understand.")})
        result=review.evaluate_candidate(real_wrong,evaluate)
        self.assertEqual(result["decision"],"no_wrong_promotion")
        self.assertEqual(result["review_rating"],"partial")
        result=review.evaluate_candidate(self.item(self.positive),lambda *_:'{}')
        self.assertFalse(result["review_valid"])
        self.assertEqual(result["decision"],"unresolved_positive")

    def test_baseline_requires_same_report_identity_case_request_and_scorer(self):
        # Standalone course validation intentionally has no runtime src tree.
        # Keep the actual identity calculation, with an explicit fixture tree.
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            course_sources=("a0_judge_calibration.py","a0_diagnostic_runner.py","grading.py",
                            "a0_spoken.py","a0_reserve_recipes.py","provider_selection.py",
                            "unified_diagnostics.py","grammar_diagnostics.py","tutor_scope.py",
                            "provider_context.py")
            for name in course_sources:
                path=root/"course"/name
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes((ROOT/name).read_bytes())
            for name in ("config.py","inference/deepseek.py","inference/provider.py"):
                path=root/"src"/"ai_tutor"/name
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text("# identity fixture: "+name,encoding="utf-8")
            with patch.object(calibration,"ROOT",root):
                case=self.positive
                panel={**self.panel,"cases":[case]}
                expected=calibration.identity_for(self.catalog,panel,[case],"deepseek",review.MODEL,
                                                  panel_path=calibration.PANEL)
                row=self.baseline_row(case)
                previous={"schema_version":1,"identity":expected,
                          "summary":{"complete":True},"results":[row]}
                self.assertEqual(len(review.prepare_panel(self.catalog,panel,calibration.PANEL,previous)),1)
                for altered in ("identity","case","request","partial"):
                    with self.subTest(altered=altered):
                        broken=deepcopy(previous)
                        if altered=="identity":
                            broken["identity"]["source_sha256"]["course/a0_diagnostic_runner.py"]="wrong"
                        elif altered=="case":
                            broken["results"][0]["kind"]="wrong"
                        elif altered=="request":
                            broken["results"][0]["trace"]["request_sha256"]="wrong"
                        else:
                            broken["summary"]["complete"]=False
                        with self.assertRaises(ValueError):
                            review.prepare_panel(self.catalog,panel,calibration.PANEL,broken)
                provider_source=root/"src"/"ai_tutor"/"inference"/"deepseek.py"
                provider_source.write_text("# changed runtime",encoding="utf-8")
                with self.assertRaises(ValueError):
                    review.prepare_panel(self.catalog,panel,calibration.PANEL,previous)
                provider_source.unlink()
                with self.assertRaises(FileNotFoundError):
                    review.prepare_panel(self.catalog,panel,calibration.PANEL,previous)

    def test_context_limit_fails_before_network(self):
        item=self.item(self.positive)
        self.assertTrue(review.preflight([item],4096)["ok"])
        self.assertFalse(review.preflight([item],64)["ok"])


if __name__=="__main__":
    unittest.main()
