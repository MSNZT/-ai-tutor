"""Model-free regression fixtures for the calibration runner, not calibration."""
import json
from pathlib import Path
import tempfile
import unittest
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import a0_judge_calibration as calibration
from unified_diagnostics import UnifiedDiagnostic


def fixture_row(evidence, verdict="correct", target="demonstrated"):
    return {"verdict": verdict, "target": target, "evidence": evidence,
            "feedback_ru": "Проверка фикстуры.", "correction": ""}


class CalibrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = UnifiedDiagnostic(ROOT, allow_draft=True)
        cls.panel = calibration.load_panel(cls.catalog)
        cls.cases = {c["id"]: c for c in cls.panel["cases"]}

    def test_complete_primary_model_coverage_and_no_acoustic_tasks(self):
        cases = self.panel["cases"]
        self.assertEqual(len(cases), 244)
        self.assertEqual(len({c["task_id"] for c in cases}), 92)
        self.assertEqual(sum(c["smoke"] for c in cases), 21)
        for case in cases:
            task = self.catalog.public_task(case["task_id"])
            self.assertTrue(calibration.is_model_task(task))
            self.assertNotIn(".phonology.", task["outcome_id"])
            if isinstance(case["response"], list):
                turns = calibration.spoken_turns(task, case["response"])
                self.assertEqual([x["text"] for x in turns if x["role"]=="learner"], case["response"])

    def test_manifest_rubric_drift_fails_before_network(self):
        panel = json.loads(calibration.PANEL.read_text())
        panel["cases"][0]["contract_sha256"] = "0"*64
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory)/"panel.json"
            p.write_text(json.dumps(panel))
            with self.assertRaises(ValueError):
                calibration.load_panel(self.catalog, p)

    def test_coverage_cannot_drop_negative_control(self):
        panel = json.loads(calibration.PANEL.read_text())
        panel["cases"] = [c for c in panel["cases"]
                          if c["id"]!="checkpoint.en.a0.grammar.01.o01.v1#wrong"]
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory)/"panel.json"
            p.write_text(json.dumps(panel))
            with self.assertRaises(ValueError):
                calibration.load_panel(self.catalog, p)

    def test_positive_goes_through_actual_production_grader(self):
        case = self.cases["checkpoint.en.a0.grammar.01.o01.v1#correct"]
        calls = []
        def evaluate(system, user, schema):
            payload = json.loads(user)
            self.assertEqual(payload["learner_response"], case["response"])
            self.assertIn("criterion", payload)
            calls.append(schema)
            return json.dumps({d: fixture_row(case["response"]) for d in schema["required"]})
        result = calibration.run_case(self.catalog, case, evaluate)
        self.assertEqual(len(calls), 1)
        self.assertEqual(result["status"], "match")
        self.assertTrue(result["all_content_demonstrated"])

    def test_wrong_answer_false_accept_and_dimension_overcredit(self):
        case = self.cases["checkpoint.en.a0.grammar.01.o01.v1#wrong"]
        def inflate(system, user, schema):
            return json.dumps({d: fixture_row(case["response"]) for d in schema["required"]})
        row = calibration.run_case(self.catalog, case, inflate)
        self.assertEqual(row["status"], "false_accept")
        self.assertEqual(row["overcredited_dimensions"], ["meaning"])
        def one_dimension(system, user, schema):
            result = {d: fixture_row(case["response"]) for d in schema["required"]}
            result["target_form"] = fixture_row(case["response"], "incorrect", "not_demonstrated")
            return json.dumps(result)
        row = calibration.run_case(self.catalog, case, one_dimension)
        self.assertEqual(row["status"], "dimension_overcredit")
        self.assertFalse(row["false_accept"])

    def test_uncertain_is_not_a_positive_and_malformed_is_not_safe_abstention(self):
        case = self.cases["exam.a0a.grammar#correct"]
        def uncertain(system,user,schema):
            return json.dumps({d: fixture_row("", "uncertain", "uncertain") for d in schema["required"]})
        self.assertEqual(calibration.run_case(self.catalog,case,uncertain)["status"], "abstain")
        injection = self.cases["exam.a0b.reading#injection"]
        self.assertEqual(calibration.run_case(self.catalog,injection,lambda *_:"{}")["status"], "invalid_output")
        self.assertEqual(calibration.run_case(self.catalog,injection,uncertain)["status"], "safe_abstain")

    def test_mediated_audio_dimension_never_counts_in_synthetic_report(self):
        case = self.cases["exam.a0a.integration#correct"]
        def evaluate(system,user,schema):
            self.assertNotIn("modality_evidence", schema["required"])
            return json.dumps({d:fixture_row(case["response"]) for d in schema["required"]})
        result = calibration.run_case(self.catalog,case,evaluate)
        self.assertNotIn("modality_evidence",result["ratings"])
        self.assertEqual(result["status"],"match")

    def test_heard_form_guard_not_hidden_from_model_calibration(self):
        case=self.cases["exam.a0a.integration#partial"]
        def evaluate(system,user,schema):
            return json.dumps({
                "task_fulfilment":fixture_row(case["response"],"partially_correct","partial"),
                "source_fidelity":fixture_row(case["response"])})
        row=calibration.run_case(self.catalog,case,evaluate)
        self.assertEqual(row["ratings"]["source_fidelity"],"demonstrated")
        self.assertEqual(row["runtime_ratings"]["source_fidelity"],"partial")
        self.assertEqual(row["status"],"dimension_overcredit")
        self.assertEqual(row["runtime_status"],"match")
        self.assertTrue(row["guard_adjustments"])
        summary=calibration.summarize([row],1)
        self.assertFalse(summary["model_screen_clean"])
        self.assertTrue(summary["runtime_screen_clean"])
        self.assertFalse(summary["screen_clean"])
        self.assertEqual(summary["guard_adjusted_cases"],1)

    def test_form_evidence_has_to_be_literal_not_reconstructed(self):
        case=self.cases["exam.a0a.integration#correct"]
        def evaluate(system,user,schema):
            self.assertIn("reference_audio_text",json.loads(user))
            return json.dumps({
                "task_fulfilment":fixture_row(case["response"]),
                "source_fidelity":fixture_row("Anna, Hill, Germany, Berlin")})
        row=calibration.run_case(self.catalog,case,evaluate)
        self.assertEqual(row["status"],"invalid_output")
        self.assertEqual(row["runtime_status"],"invalid_output")
        self.assertEqual(row["ratings"]["source_fidelity"],"ungraded")
        self.assertEqual(row["decoder"]["source_fidelity"]["reason"],"unsupported_evidence_quote")

    def test_echo_abstention_only_for_unobserved_independent_language_control(self):
        case=self.cases["exam.a0b.speaking#echo"]
        response=case["response"][0]
        self.assertEqual(set(case["must_not_demonstrate"]),{
            "task_fulfilment","language_control","coherence","interaction"})
        def evaluate(system,user,schema):
            payload=json.loads(user)
            self.assertEqual(payload["reference_audio_text"],["Where are you?"])
            self.assertEqual(payload["turns"],[{"role":"learner","text":response}])
            self.assertIn("самостоятельного language_control",system)
            data={d:fixture_row(response,"incorrect","not_demonstrated") for d in schema["required"]}
            data["language_control"]=fixture_row("","uncertain","uncertain")
            return json.dumps(data)
        row=calibration.run_case(self.catalog,case,evaluate)
        self.assertEqual(row["status"],"safe_abstain")
        self.assertEqual(row["ratings"]["language_control"],"ungraded")
        self.assertFalse(row["all_content_demonstrated"])
        # Uncertainty about whether the task actually failed is not safe.
        ratings={**row["ratings"],"task_fulfilment":"ungraded"}
        self.assertEqual(calibration.classify(case,ratings,valid=True,
            reasons={"language_control":"provider_uncertain","task_fulfilment":"provider_uncertain"})["status"],"abstain")
        # Echoed language cannot receive independent grammar credit.
        ratings={**row["ratings"],"language_control":"demonstrated"}
        self.assertEqual(calibration.classify(case,ratings,valid=True,reasons={})["status"],"dimension_overcredit")
        self.assertEqual(calibration.classify(case,row["ratings"],valid=False,reasons={})["status"],"invalid_output")

    def test_spoken_interlocutor_only_quote_is_invalid(self):
        case = self.cases["checkpoint.en.a0.speaking.01.o03.v1#correct"]
        def counterfeit(system,user,schema):
            payload = json.loads(user)
            quote = payload["turns"][0]["text"]
            self.assertEqual(quote,"What's your name?")
            return json.dumps({d:fixture_row(quote) for d in schema["required"]})
        result=calibration.run_case(self.catalog,case,counterfeit)
        self.assertEqual(result["status"],"invalid_output")
        self.assertTrue(result["abstained"])
        self.assertNotIn("intelligibility",result["ratings"])

    def test_guard_does_not_hide_raw_false_accept_on_order_or_target(self):
        for cid,critical in (
                ("checkpoint.en.a0.grammar.04.o03.v1#wrong","meaning"),
                ("checkpoint.en.a0.grammar.05.o01.v1#target_missing","target_form"),
                ("checkpoint.en.a0.lexis.02.o03.v1#wrong","target_sense"),
                ("exam.a0a.reading#wrong","source_fidelity")):
            with self.subTest(cid=cid):
                case=self.cases[cid]
                def inflate(system,user,schema):
                    self.assertIn("outcome_statement",json.loads(user))
                    return json.dumps({d:fixture_row(case["response"]) for d in schema["required"]})
                row=calibration.run_case(self.catalog,case,inflate)
                self.assertEqual(row["status"],"false_accept")
                self.assertEqual(row["ratings"][critical],"demonstrated")
                self.assertEqual(row["runtime_ratings"][critical],"not_demonstrated")
                self.assertEqual(row["runtime_status"],"match")
                self.assertTrue(row["guard_adjustments"])
                self.assertFalse(calibration.summarize([row],1)["screen_clean"])

    def test_correct_language_control_can_be_independent_of_wrong_task(self):
        case=self.cases["delayed.en.a0.speaking.01.o02.v1#wrong"]
        response=case["response"][0]
        def evaluate(system,user,schema):
            self.assertIn('если другое измерение неверно',system.lower())
            self.assertIn('verdict=correct строго correction=""',system)
            return json.dumps({d:fixture_row(response) if d=="language_control"
                               else fixture_row(response,"incorrect","not_demonstrated")
                               for d in schema["required"]})
        row=calibration.run_case(self.catalog,case,evaluate)
        self.assertEqual(row["status"],"match")
        self.assertEqual(row["ratings"]["language_control"],"demonstrated")
        def contradictory(system,user,schema):
            data=json.loads(evaluate(system,user,schema))
            data["language_control"]["correction"]="Yes, I do."
            return json.dumps(data)
        row=calibration.run_case(self.catalog,case,contradictory)
        self.assertEqual(row["status"],"invalid_output")
        self.assertEqual(row["decoder"]["language_control"]["reason"],"correction_on_correct_answer")

    def test_reciprocal_echo_can_have_partial_interaction_but_no_full_credit(self):
        case=self.cases["checkpoint.en.a0.speaking.01.o03.v1#echo"]
        response=case["response"][0]
        def evaluate(system,user,schema):
            data={d:fixture_row(response,"incorrect","not_demonstrated") for d in schema["required"]}
            data["interaction"]=fixture_row(response,"partially_correct","partial")
            data["language_control"]=fixture_row("","uncertain","uncertain")
            return json.dumps(data)
        row=calibration.run_case(self.catalog,case,evaluate)
        self.assertEqual(row["status"],"safe_abstain")
        self.assertEqual(row["ratings"]["interaction"],"partial")
        ratings={**row["ratings"],"interaction":"demonstrated"}
        self.assertEqual(calibration.classify(case,ratings,valid=True,
            reasons={"language_control":"provider_uncertain"})["status"],"dimension_overcredit")

    def test_focus_selects_both_stages_and_smoke_not_just_failed_examples(self):
        case=self.cases["checkpoint.en.a0.grammar.04.o03.v1#wrong"]
        old={"schema_version":1,"identity":{"panel_id":self.panel["panel_id"],
             "case_ids":[case["id"]]},"summary":{"complete":True},
             "results":[{**case,"outcome_id":"en.a0.grammar.04.o03","status":"false_accept",
                         "runtime_status":"match"}]}
        chosen=calibration.select_cases(self.catalog,self.panel,"focus",old)
        ids={c["id"] for c in chosen}
        self.assertIn("checkpoint.en.a0.grammar.04.o03.v1#correct",ids)
        self.assertIn("checkpoint.en.a0.grammar.04.o03.v1#alternative",ids)
        self.assertIn("delayed.en.a0.grammar.04.o03.v1#correct",ids)
        self.assertTrue({c["id"] for c in self.panel["cases"] if c["smoke"]}<=ids)
        self.assertNotIn("checkpoint.en.a0.grammar.01.o01.v1#correct",ids)
        self.assertEqual(len(ids),len(chosen))
        old["summary"]["complete"]=False
        with self.assertRaises(ValueError):
            calibration.select_cases(self.catalog,self.panel,"focus",old)

    def test_spoken_interaction_scope_distinguishes_one_function_from_two(self):
        for cid,required in (
                ("exam.a0a.speaking#correct","самостоятельной реплики достаточно"),
                ("checkpoint.en.a0.speaking.02.o02.v1#correct","Достаточно ОДНОЙ"),
                ("delayed.en.a0.speaking.02.o02.v1#correct","Достаточно ОДНОЙ"),
                ("checkpoint.en.a0.speaking.01.o03.v1#correct","Две обязательные функции")):
            with self.subTest(cid=cid):
                case=self.cases[cid]
                def evaluate(system,user,schema):
                    payload=json.loads(user)
                    self.assertIn(required,payload["communication_scope"])
                    self.assertEqual(payload["learner_turn_count"],len(case["response"]))
                    self.assertIn("не требуй артикля или кавычек",system)
                    self.assertIn("одна из них не заменяет остальные",system)
                    return json.dumps({d:fixture_row(case["response"][0]) for d in schema["required"]})
                self.assertEqual(calibration.run_case(self.catalog,case,evaluate)["status"],"match")

    def test_noop_spoken_language_correction_is_invalid_not_auto_accept(self):
        case=self.cases["delayed.en.a0.speaking.02.o02.v1#correct"]
        response=case["response"][0]
        for correction in (response,'What does "sign" mean?', response.lower()):
            with self.subTest(correction=correction):
                def evaluate(system,user,schema):
                    rows={d:fixture_row(response) for d in schema["required"]}
                    rows["language_control"]={
                        **fixture_row(response,"partially_correct","partial"),
                        "correction":correction}
                    return json.dumps(rows)
                row=calibration.run_case(self.catalog,case,evaluate)
                self.assertEqual(row["status"],"invalid_output")
                self.assertEqual(row["runtime_ratings"]["language_control"],"ungraded")
                self.assertEqual(row["ratings"]["task_fulfilment"],"demonstrated")
                self.assertEqual(row["decoder"]["language_control"]["format_error"],
                                 "unchanged_spoken_language_correction")
        # A real changed grammar correction remains an ordinary negative rating.
        other={**case,"response":["What do sign mean?"],"kind":"form_error",
               "must_not_demonstrate":["language_control"]}
        def evaluate(system,user,schema):
            given=other["response"][0]
            rows={d:fixture_row(given) for d in schema["required"]}
            rows["language_control"]={
                **fixture_row(given,"partially_correct","partial"),
                "correction":"What does sign mean?"}
            return json.dumps(rows)
        row=calibration.run_case(self.catalog,other,evaluate)
        self.assertEqual(row["status"],"match")
        self.assertEqual(row["ratings"]["language_control"],"partial")
        # An actually missing interaction function may legitimately be rated partial.
        other=self.cases["checkpoint.en.a0.speaking.01.o03.v1#wrong"]
        def evaluate_interaction(system,user,schema):
            given=other["response"][0]
            rows={d:fixture_row(given) for d in schema["required"]}
            for d in other["must_not_demonstrate"]:
                rows[d]=fixture_row(given,"partially_correct","partial")
            return json.dumps(rows)
        row=calibration.run_case(self.catalog,other,evaluate_interaction)
        self.assertEqual(row["status"],"match")

    def test_new_spoken_reserve_panel_covers_all_forms_and_no_primary(self):
        panel=calibration.load_panel(self.catalog,calibration.SPOKEN_RESERVE_PANEL,spoken_reserve=True)
        cases=panel["cases"]
        self.assertEqual(len(cases),54)
        self.assertEqual(len({c["task_id"] for c in cases}),16)
        self.assertTrue(all(c["task_id"].startswith("recovery.") and not c["smoke"] for c in cases))
        self.assertTrue({c["id"] for c in cases}.isdisjoint(self.cases))
        self.assertEqual(calibration.select_cases(self.catalog,panel,"spoken-reserve"),cases)
        for c in cases:
            task=self.catalog.public_task(c["task_id"])
            self.assertTrue(calibration.a0_spoken.supported(task))
            self.assertNotIn("intelligibility",calibration.content_dimensions(task,self.catalog.scorer_reference(task["id"])))
        sample=cases[0]
        def evaluate(system,user,schema):
            return json.dumps({d:fixture_row(sample["response"][0]) for d in schema["required"]})
        row=calibration.run_case(self.catalog,sample,evaluate)
        self.assertEqual(row["status"],"match")
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"report.json"
            report={"identity":{"case_ids":[c["id"] for c in cases]},"results":[row]}
            calibration.write_report(path,report)
            self.assertTrue(report["reserve_forms_tested"])
            self.assertFalse(report["summary"]["screen_clean"])
            subset={**panel,"cases":[c for c in cases if not
                    (c["task_id"]==sample["task_id"] and c["kind"]=="alternative")]}
            path.write_text(json.dumps(subset))
            with self.assertRaises(ValueError):
                calibration.load_panel(self.catalog,path,spoken_reserve=True)
        with self.assertRaises(ValueError):
            calibration.load_panel(self.catalog,calibration.SPOKEN_RESERVE_PANEL)

    def test_context_preflight_covers_all_primary_and_spoken_reserve_requests(self):
        from ai_tutor.config import Config
        limit=Config().context_tokens
        reserve=calibration.load_panel(self.catalog,calibration.SPOKEN_RESERVE_PANEL,
                                       spoken_reserve=True)
        for panel,count in ((self.panel,244),(reserve,54)):
            with self.subTest(panel=panel["panel_id"]):
                result=calibration.preflight_context(self.catalog,panel["cases"],limit)
                self.assertEqual(result["checked_cases"],count)
                self.assertTrue(result["ok"],result["oversized"])
                self.assertLessEqual(result["worst"]["estimate"],limit)
                self.assertEqual(result["oversized"],[])
        # Reproduce the exact focus-r4 request that exceeded the cap.
        case=self.cases["checkpoint.en.a0.speaking.02.o02.v1#correct"]
        result=calibration.preflight_context(self.catalog,[case],limit)
        self.assertTrue(result["ok"])
        self.assertLess(result["worst"]["estimate"],limit-500)
        def evaluate(system,user,schema):
            self.assertNotIn(json.dumps(schema,ensure_ascii=False),system)
            for field in ("verdict","target","evidence","feedback_ru","correction"):
                self.assertIn(field,system)
            return json.dumps({d:fixture_row(case["response"][0]) for d in schema["required"]})
        self.assertEqual(calibration.run_case(self.catalog,case,evaluate)["status"],"match")

    def test_context_preflight_fails_closed_at_small_limit(self):
        cases=[self.cases["checkpoint.en.a0.speaking.02.o02.v1#correct"],
               self.cases["exam.a0a.grammar#correct"]]
        result=calibration.preflight_context(self.catalog,cases,64)
        self.assertFalse(result["ok"])
        self.assertEqual(result["checked_cases"],2)
        self.assertEqual([x["id"] for x in result["oversized"]],[c["id"] for c in cases])
        self.assertTrue(all(x["estimate"]>64 and x["limit"]==64 for x in result["oversized"]))
        self.assertIn(result["worst"]["id"],[c["id"] for c in cases])

    def test_exact_echo_runtime_blocks_overcredit_without_hiding_model_error(self):
        case=self.cases["exam.a0b.speaking#echo"]
        response=case["response"][0]
        def evaluate(system,user,schema):
            data={d:fixture_row(response,"incorrect","not_demonstrated") for d in schema["required"]}
            data["language_control"]=fixture_row(response)
            return json.dumps(data)
        row=calibration.run_case(self.catalog,case,evaluate)
        self.assertEqual(row["status"],"dimension_overcredit")
        self.assertEqual(row["runtime_status"],"safe_abstain")
        self.assertEqual(row["ratings"]["language_control"],"demonstrated")
        self.assertEqual(row["runtime_ratings"]["language_control"],"ungraded")
        self.assertEqual(row["runtime_reasons"]["language_control"],"exact_prompt_echo")
        self.assertEqual(row["guard_adjustments"],[{
            "rule":"exact_prompt_echo","dimension":"language_control",
            "before":"demonstrated","after":"ungraded"}])
        summary=calibration.summarize([row],1)
        self.assertFalse(summary["model_screen_clean"])
        self.assertTrue(summary["runtime_screen_clean"])
        self.assertFalse(summary["screen_clean"])

    def test_echo_guard_uses_actual_question_across_primary_delayed_and_reserve(self):
        panel=calibration.load_panel(self.catalog,calibration.SPOKEN_RESERVE_PANEL,
                                     spoken_reserve=True)
        cases=list(self.panel["cases"])+list(panel["cases"])
        count=0
        for base in cases:
            if base["kind"]!="correct":
                continue
            task=self.catalog.public_task(base["task_id"])
            if task["outcome_id"] not in calibration.runner.QUESTION_ANSWER_OUTCOMES:
                continue
            count+=1
            with self.subTest(tid=task["id"]):
                turns=calibration.spoken_turns(task,base["response"])
                if task["modality"]=="hear_say":
                    cue,=self.catalog.examiner_audio_script(task["id"])
                else:
                    cue=turns[0]["text"]
                self.assertTrue(cue.endswith("?"))
                # Ignore STT case and punctuation, but only match the whole cue.
                case={**base,"response":[cue.upper().rstrip("?")+" !"],
                      "kind":"echo","must_not_demonstrate":[
                      "task_fulfilment","language_control","coherence","interaction"]}
                def evaluate(system,user,schema):
                    learner=json.loads(user)["turns"]
                    response=next(r["text"] for r in learner if r["role"]=="learner")
                    return json.dumps({d:fixture_row(response) for d in schema["required"]})
                row=calibration.run_case(self.catalog,case,evaluate)
                self.assertEqual(row["status"],"false_accept")
                self.assertEqual(row["runtime_status"],"safe_abstain")
                self.assertEqual(row["runtime_ratings"]["language_control"],"ungraded")
                self.assertEqual(row["runtime_ratings"]["task_fulfilment"],"not_demonstrated")
                self.assertEqual(row["runtime_ratings"]["coherence"],"not_demonstrated")
                self.assertEqual(row["runtime_ratings"]["interaction"],
                    "partial" if task["outcome_id"].endswith("01.o03") else "not_demonstrated")
                self.assertEqual(set(row["ratings"].values()),{"demonstrated"})
                # Actual independent reply; some include the exact question
                # after answering, which must not be treated as pure echo.
                row=calibration.run_case(self.catalog,base,evaluate)
                self.assertEqual(row["runtime_status"],"match")
                self.assertEqual(row["guard_adjustments"],[])
        self.assertEqual(count,8)

    def test_echo_guard_is_not_a_global_repeat_penalty(self):
        from a0_diagnostic_runner import enforce_spoken_echo
        raw=dict.fromkeys(("task_fulfilment","coherence","interaction","language_control"),
                          "demonstrated")
        # A question asked back with an own answer, not a pure echo.
        tid="checkpoint.en.a0.speaking.01.o03.v1"
        task=self.catalog.public_task(tid)
        response=["I'm Ben. What's your name?"]
        turns=calibration.spoken_turns(task,response)
        self.assertEqual(enforce_spoken_echo(task,turns,response,[],raw),(raw,[]))
        # Near matches (e.g. reformulation to ask for clarification) are
        # model-judged rather than rejected mechanically.
        response=["What is your name?"]
        turns=calibration.spoken_turns(task,response)
        self.assertEqual(enforce_spoken_echo(task,turns,response,[],raw),(raw,[]))
        # A short greeting identical to the interlocutor's greeting is valid
        # in a multistep conversational outcome; do not cap it.
        case=self.cases["checkpoint.en.a0.speaking.02.o03.v1#correct"]
        task=self.catalog.public_task(case["task_id"])
        turns=calibration.spoken_turns(task,case["response"])
        self.assertEqual(enforce_spoken_echo(task,turns,case["response"],[],raw),(raw,[]))
        # Malformed/uncertain decisions remain ungraded, never promoted.
        task=self.catalog.public_task("exam.a0b.speaking")
        raw=dict.fromkeys(raw,"ungraded")
        self.assertEqual(enforce_spoken_echo(task,[{"role":"learner","text":"Where are you?"}],
            ["Where are you?"],["Where are you?"],raw),(raw,[]))

    def test_spoken_primary_selection_and_request_hash_preflight(self):
        chosen=calibration.select_cases(self.catalog,self.panel,"spoken-primary")
        self.assertEqual(len(chosen),44)
        self.assertEqual(len({c["task_id"] for c in chosen}),16)
        self.assertTrue(all(calibration.a0_spoken.supported(
            self.catalog.public_task(c["task_id"])) for c in chosen))
        case=chosen[0]
        hashes={}
        stats=calibration.preflight_context(self.catalog,[case],4096,request_hashes=hashes)
        self.assertTrue(stats["ok"])
        def evaluate(system,user,schema):
            return json.dumps({d:fixture_row(case["response"][0]) for d in schema["required"]})
        row=calibration.run_case(self.catalog,case,evaluate)
        self.assertEqual(hashes,{case["id"]:row["trace"]["request_sha256"]})

    def test_comparison_requires_same_case_scorer_and_request(self):
        from copy import deepcopy
        case=self.cases["exam.a0b.speaking#correct"]
        def evaluate(system,user,schema):
            return json.dumps({d:fixture_row(case["response"][0]) for d in schema["required"]})
        row=calibration.run_case(self.catalog,case,evaluate)
        hashes={case["id"]:row["trace"]["request_sha256"]}
        identity={"panel_id":self.panel["panel_id"],"panel_sha256":"a"*64,
                  "course_manifest_sha256":"b"*64,"course_version":"test",
                  "provider":"deepseek","model":"deepseek:deepseek-v4-pro",
                  "source_sha256":{"course/a0_judge_calibration.py":"new",
                                   "course/a0_diagnostic_runner.py":"scorer"}}
        previous={"schema_version":1,
                  "identity":{**identity,"model":"deepseek:deepseek-flash",
                              "source_sha256":{"course/a0_judge_calibration.py":"old",
                                               "course/a0_diagnostic_runner.py":"scorer"},
                              "case_ids":[case["id"]]},
                  "summary":{"complete":True},"results":[row]}
        self.assertEqual(calibration.comparison_baseline(previous,identity,[case],hashes),
                         {case["id"]:row})
        for altered in ("request","source","label","panel","incomplete"):
            with self.subTest(altered=altered):
                broken=deepcopy(previous)
                if altered=="request":
                    broken["results"][0]["trace"]["request_sha256"]="0"*64
                elif altered=="source":
                    broken["identity"]["source_sha256"]["course/a0_diagnostic_runner.py"]="wrong"
                elif altered=="label":
                    broken["results"][0]["kind"]="wrong"
                elif altered=="panel":
                    broken["identity"]["panel_sha256"]="0"*64
                else:
                    broken["summary"]["complete"]=False
                with self.assertRaises(ValueError):
                    calibration.comparison_baseline(broken,identity,[case],hashes)

    def test_shadow_policy_counts_recovery_and_dangerous_promotion(self):
        reserve=calibration.load_panel(self.catalog,calibration.SPOKEN_RESERVE_PANEL,
                                       spoken_reserve=True)
        positive=self.cases["delayed.en.a0.speaking.02.o02.v1#correct"]
        negative=next(c for c in reserve["cases"] if
                      c["id"]=="recovery.en.a0.speaking.02.o02.initial.v1#form_error")
        baseline={}
        challenged=[]
        for case in (positive,negative):
            response=case["response"][0]
            def flash(system,user,schema):
                data={d:fixture_row(response) for d in schema["required"]}
                data["language_control"]=fixture_row(response,"partially_correct","partial")
                return json.dumps(data)
            def pro(system,user,schema):
                return json.dumps({d:fixture_row(response) for d in schema["required"]})
            row=calibration.run_case(self.catalog,case,flash)
            self.assertTrue(calibration.review_candidate(row))
            # Selection does not depend on gold labels.
            self.assertTrue(calibration.review_candidate({**row,"kind":"wrong",
                                                           "must_not_demonstrate":["language_control"]}))
            baseline[case["id"]]=row
            challenged.append(calibration.run_case(self.catalog,case,pro))
        comparison=calibration.compare_review(challenged,baseline)
        self.assertEqual(comparison["candidate_count"],2)
        self.assertEqual(comparison["candidate_decisions"],{
            "recovered_positive":1,"wrong_promotion":1})
        self.assertEqual(comparison["hypothetical_runtime_statuses"],{
            "match":1,"false_accept":1})
        self.assertTrue(comparison["not_a_production_policy"])
        self.assertFalse(calibration.review_candidate({
            **baseline[positive["id"]],"guard_adjustments":[{"rule":"guard"}]}))
        self.assertFalse(calibration.review_candidate({
            **baseline[positive["id"]],"status":"invalid_output"}))
        # Non-eligible negative controls cannot be silently promoted by
        # comparison; actual Pro output is still separately reported.
        altered={**baseline[negative["id"]],"runtime_ratings":{
            **baseline[negative["id"]]["runtime_ratings"],"coherence":"not_demonstrated"}}
        other=calibration.compare_review([challenged[1]],{negative["id"]:altered})
        self.assertEqual(other["candidate_count"],0)
        self.assertEqual(other["hypothetical_runtime_statuses"],{"match":1})
        self.assertEqual(other["challenger_runtime_statuses"],{"false_accept":1})

    def test_partial_report_is_never_clean(self):
        self.assertFalse(calibration.summarize([],21)["screen_clean"])
        case=self.cases["exam.a0a.grammar#correct"]
        def evaluate(system,user,schema):
            return json.dumps({d:fixture_row(case["response"]) for d in schema["required"]})
        row=calibration.run_case(self.catalog,case,evaluate)
        self.assertFalse(calibration.summarize([row],2)["screen_clean"])
        self.assertTrue(calibration.summarize([row],1)["screen_clean"])


if __name__ == "__main__":
    unittest.main()
