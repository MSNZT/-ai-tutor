"""Регрессии выборочной перепроверки A0 без API и тестовых расходов."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock,patch
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import a0_spoken_review as review
import a0_spoken_desktop as desktop
import a0_judge_calibration as calibration
from desktop_protocol import SessionControl


def fixture(answer,verdict="correct",target="demonstrated",correction=""):
    return {"verdict":verdict,"target":target,"evidence":answer,
            "feedback_ru":"Проверка фикстуры.","correction":correction}


class ReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog=calibration.UnifiedDiagnostic(ROOT,allow_draft=True)

    def inputs(self,tid,replies):
        task=self.catalog.public_task(tid)
        return calibration.spoken_turns(task,replies)

    def first(self,answer,disputed="language_control"):
        def evaluate(system,user,schema):
            rows={d:fixture(answer) for d in schema["required"]}
            if disputed:
                rows[disputed]=fixture(answer,"partially_correct","partial","Could you repeat that, please?")
            return json.dumps(rows)
        return evaluate

    def test_blind_second_request_and_preserved_initial_model_rating(self):
        tid="delayed.en.a0.speaking.02.o01.v1"
        answer="Repeat, please."
        turns=self.inputs(tid,[answer])
        first=Mock(side_effect=self.first(answer))
        def second(system,user,schema):
            payload=json.loads(user)
            self.assertEqual(payload["dimensions"],["language_control"])
            self.assertEqual(payload["review_dimension"],"language_control")
            self.assertEqual(payload["turns"],turns)
            self.assertNotIn("baseline_ratings",payload)
            self.assertNotIn("expected",payload)
            self.assertNotIn("feedback_ru",payload)
            self.assertEqual(schema["required"],["language_control"])
            return json.dumps({"language_control":fixture(answer)})
        extra=Mock(side_effect=second)
        result=review.grade_with_review(self.catalog,tid,turns,first,extra)
        self.assertEqual(first.call_count,1)
        self.assertEqual(extra.call_count,1)
        self.assertEqual(result["ratings"]["language_control"],"demonstrated")
        self.assertEqual(result["model_ratings"]["language_control"],"partial")
        self.assertEqual(result["criterion_review"]["status"],"promoted")
        self.assertEqual(result["guard_adjustments"],[])

    def test_short_answers_in_multi_turn_dialogue_can_recover_task_not_grammar(self):
        tid="delayed.en.a0.speaking.02.o03.v1"
        replies=["Hello, I'm Eva.","I'm from Poland.","No, I don't.","See you!"]
        turns=self.inputs(tid,replies)
        def first(system,user,schema):
            rows={d:fixture(replies[0]) for d in schema["required"]}
            rows["task_fulfilment"]=fixture(replies[2],"partially_correct","partial","No, I don't like tea.")
            return json.dumps(rows)
        def second(system,user,schema):
            self.assertEqual(schema["required"],["task_fulfilment"])
            self.assertEqual(json.loads(user)["turns"],turns)
            return json.dumps({"task_fulfilment":fixture(replies[2])})
        r=review.grade_with_review(self.catalog,tid,turns,first,second)
        self.assertEqual(r["criterion_review"]["dimension"],"task_fulfilment")
        self.assertEqual(r["criterion_review"]["status"],"promoted")
        self.assertEqual(r["model_ratings"]["task_fulfilment"],"partial")
        self.assertEqual(r["ratings"]["task_fulfilment"],"demonstrated")

    def test_unchanged_wrong_answer_invalid_or_unavailable_extra(self):
        tid="recovery.en.a0.speaking.02.o02.initial.v1"
        answer="I doesn't understand."
        turns=self.inputs(tid,[answer])
        def evaluate(system,user,schema):
            rows={d:fixture(answer) for d in schema["required"]}
            rows["language_control"]=fixture(answer,"partially_correct","partial","I don't understand.")
            return json.dumps(rows)
        def unavailable(*_):
            raise TimeoutError("network")
        for extra,status in (
            (lambda *_:json.dumps({"language_control":fixture(answer,"incorrect",
                "not_demonstrated","I don't understand.")}),"retained"),
            (lambda *_:json.dumps({"language_control":fixture("Could you spell your name?")}),"invalid"),
            (lambda *_:"{}","invalid"),
            (unavailable,"unavailable"),
        ):
            with self.subTest(status=status):
                first=Mock(side_effect=evaluate)
                second=Mock(side_effect=extra)
                r=review.grade_with_review(self.catalog,tid,turns,first,second)
                self.assertEqual(r["ratings"],r["model_ratings"])
                self.assertEqual(r["ratings"]["language_control"],"partial")
                self.assertEqual(r["criterion_review"]["status"],status)
                self.assertEqual(first.call_count,1)
                self.assertEqual(second.call_count,1)

    def test_full_multidimensional_ungraded_wrong_criterion_and_echo_do_not_review(self):
        tid="delayed.en.a0.speaking.02.o01.v1"
        answer="Repeat, please."
        turns=self.inputs(tid,[answer])
        def two(*args):
            row=json.loads(self.first(answer)(*args))
            row["task_fulfilment"]=fixture(answer,"partially_correct","partial","Please repeat.")
            return json.dumps(row)
        def bad_first(*args):
            row=json.loads(self.first(answer)(*args))
            row["language_control"]["evidence"]="invented"
            return json.dumps(row)
        for callback in (self.first(answer,None),self.first(answer,"coherence"),two,bad_first,
                         lambda *_:"{}"):
            extra=Mock()
            r=review.grade_with_review(self.catalog,tid,turns,callback,extra)
            extra.assert_not_called()
            self.assertNotIn("criterion_review",r)
        echo_tid="checkpoint.en.a0.speaking.01.o03.v1"
        echo="What's your name?"
        extra=Mock()
        r=review.grade_with_review(self.catalog,echo_tid,self.inputs(echo_tid,[echo]),self.first(echo),extra)
        extra.assert_not_called()
        self.assertTrue(r["guard_adjustments"])
        self.assertNotIn("criterion_review",r)

    def test_cancellation_of_review_propagates(self):
        tid="delayed.en.a0.speaking.02.o01.v1"
        answer="Repeat, please."
        with self.assertRaises(SessionControl):
            review.grade_with_review(self.catalog,tid,self.inputs(tid,[answer]),self.first(answer),
                Mock(side_effect=SessionControl("stopped")))


class DesktopReviewTests(unittest.TestCase):
    def execute(self,provider,flag=None,assisted=False):
        store=Mock()
        store.record_spoken_content.return_value={"rating":"demonstrated","assisted":assisted}
        host=Mock()
        host.profile="p"
        host.session=SimpleNamespace(diagnostics=store,catalog=object())
        host.provider.reviewer=provider
        host.io.capture_diagnostic.return_value={"text":"Hello, I'm Sam.","wav":b"fixture","confirmed":False}
        host.port.ask.return_value=("accept_transcript","")
        exposure={"task":{"id":"exam.a0a.speaking","outcome_id":"en.a0.speaking.01.o01",
                          "modality":"say","clip_id":None},"attempt_id":"a","resumed":assisted}
        baseline={"ratings":{"task_fulfilment":"demonstrated"}}
        promoted={**baseline,"criterion_review":{"policy":review.REVIEW_POLICY,
                      "dimension":"language_control","status":"promoted"}}
        def wrapped(catalog,tid,turns,evaluate,extra):
            extra("s","u",{})
            with self.assertRaises(RuntimeError):
                extra("s","u",{})
            return promoted
        host.measure.side_effect=lambda _,run:run()
        with patch.dict(desktop.os.environ,{},clear=True):
            if flag is not None:
                desktop.os.environ["AI_TUTOR_A0_FLASH_REVIEW"]=flag
            with patch.object(desktop,"validate_spoken_capture"),patch.object(
                desktop,"grade_spoken",return_value=baseline) as one,patch.object(
                desktop.a0_spoken_review,"grade_with_review",side_effect=wrapped) as two:
                desktop.run(host,exposure,play=Mock(),summary=Mock())
        return one,two,store,host

    def test_only_approved_flash_fresh_attempt_and_server_opt_out(self):
        for provider,flag,assisted,wanted in (
            (review.MODEL,None,False,True),
            (review.MODEL,"0",False,False),
            ("local:gemma",None,False,False),
            ("deepseek:other-model",None,False,False),
            (review.MODEL,None,True,False),
        ):
            with self.subTest(provider=provider,flag=flag,assisted=assisted):
                one,two,store,host=self.execute(provider,flag,assisted)
                self.assertEqual(two.call_count,int(wanted))
                self.assertEqual(one.call_count,int(not wanted))
                self.assertEqual(host.provider.evaluate.call_count,int(wanted))
                if wanted:
                    host.provider.evaluate.assert_called_once_with("s","u",{},retry=False)
                saved=store.record_spoken_content.call_args.kwargs
                self.assertEqual(saved["assisted"],assisted)
                self.assertEqual(review.REVIEW_POLICY in saved["reviewer"],wanted)


if __name__=="__main__":
    unittest.main()
