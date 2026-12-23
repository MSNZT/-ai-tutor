"""Регрессии независимой панели Flash без сетевых вызовов."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import a0_judge_flash_challenge as challenge
import a0_judge_calibration as calibration


def fixture(answer,verdict="correct",target="demonstrated",correction=""):
    return {"verdict":verdict,"target":target,"evidence":answer,
            "feedback_ru":"Проверка фикстуры.","correction":correction}


class ChallengeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog=calibration.UnifiedDiagnostic(ROOT,allow_draft=True)
        cls.panel,cls.items=challenge.load_challenge(cls.catalog)

    def item(self,suffix):
        return next(i for i in self.items if i["case"]["id"]=="flash-challenge."+suffix)

    def test_new_examples_cover_both_labels_and_preflight(self):
        self.assertEqual(len(self.items),28)
        self.assertEqual(sum(i["case"]["expected_demonstrated"] for i in self.items),14)
        self.assertEqual(len({i["outcome_id"] for i in self.items}),7)
        self.assertTrue(challenge.review.preflight(self.items,4096)["ok"])
        self.assertTrue(challenge.review.preflight(
            [{**i,"request":i["original"]} for i in self.items],4096)["ok"])

    def test_rejects_contract_drift_lost_control_and_reused_known_response(self):
        for altered in ("contract","count","known","label"):
            with self.subTest(altered=altered),tempfile.TemporaryDirectory() as tmp:
                doc=deepcopy(self.panel)
                if altered=="contract":
                    doc["cases"][0]["contract_sha256"]="wrong"
                elif altered=="count":
                    doc["cases"].pop()
                elif altered=="known":
                    doc["cases"][0]["response"]=["Can you say that again, please?"]
                else:
                    doc["cases"][0]["expected_demonstrated"]=False
                path=Path(tmp)/"challenge.json"
                path.write_text(json.dumps(doc),encoding="utf-8")
                with self.assertRaises(ValueError):
                    challenge.load_challenge(self.catalog,path)

    def test_direct_criterion_counts_are_independent_of_global_kind(self):
        item=self.item("clarification-wrong-task-grammar-ok")
        case=item["case"]
        calls=[]
        def evaluate(system,user,schema):
            payload=json.loads(user)
            self.assertNotIn("expected_demonstrated",payload)
            self.assertNotIn("note",payload)
            self.assertNotIn("baseline_ratings",payload)
            self.assertNotIn("must_not_demonstrate",payload)
            dims=schema["required"]
            calls.append(dims)
            rows={d:fixture(case["response"][0]) for d in dims}
            if "task_fulfilment" in dims:
                rows["task_fulfilment"]=fixture(case["response"][0],"incorrect",
                    "not_demonstrated","I don't understand.")
            return json.dumps(rows)
        result=challenge.run_case(self.catalog,item,evaluate)
        self.assertEqual(len(calls),2)
        self.assertEqual(calls[-1],["language_control"])
        self.assertEqual(result["criterion_status"],"match")
        self.assertEqual(result["baseline"]["runtime_status"],"match")
        self.assertFalse(result["shadow"]["promoted"])
        self.assertTrue(result["shadow"]["eligible_but_untested"])

    def test_promotion_cannot_bypass_guards_and_tracks_wrong_promotions(self):
        for suffix,wrong in (("rep-politeness-ok",False),("rep-politeness-bad",True)):
            case=self.item(suffix)["case"]
            baseline={"modality":"dialogue","status":"match","runtime_reasons":{},
                     "runtime_ratings":{"language_control":"partial","task_fulfilment":"demonstrated",
                       "coherence":"demonstrated","interaction":"demonstrated"},"guard_adjustments":[]}
            focused={"review_valid":True,"review_rating":"demonstrated","dimension":"language_control"}
            shadow=challenge.simulate(case,baseline,focused)
            self.assertTrue(shadow["promoted"])
            self.assertEqual(shadow["wrong_promotion"],wrong)
            self.assertEqual(shadow["recovered_positive"],not wrong)
            self.assertFalse(challenge.simulate(case,{**baseline,"guard_adjustments":[{}]},focused)["promoted"])
            self.assertFalse(challenge.simulate(case,{**baseline,"status":"invalid_output"},focused)["promoted"])
            self.assertFalse(challenge.simulate(case,baseline,{**focused,"review_valid":False})["promoted"])
            self.assertFalse(challenge.simulate(case,baseline,{**focused,"dimension":"coherence"})["promoted"])
            self.assertFalse(challenge.simulate(case,{**baseline,"runtime_ratings":{
                **baseline["runtime_ratings"],"coherence":"partial"}},focused)["promoted"])

    def test_abstention_and_partial_run_are_not_clean(self):
        self.assertEqual(challenge.criterion_status(False,{"review_valid":True,"review_rating":"ungraded"}),"abstain")
        self.assertEqual(challenge.criterion_status(False,{"review_valid":False,"review_rating":"ungraded"}),"invalid_output")
        self.assertEqual(challenge.criterion_status(False,{"review_valid":True,"review_rating":"demonstrated"}),"false_accept")
        self.assertEqual(challenge.criterion_status(True,{"review_valid":True,"review_rating":"partial"}),"false_reject")
        self.assertFalse(challenge.summarize([],28,"interrupted")["criterion_screen_clean"])


if __name__=="__main__":
    unittest.main()
