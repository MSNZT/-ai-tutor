"""Детерминированные контракты текстового replay; без сети и моделей."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from course_stt_deepseek_repair import (aggregate, applied, case, controls,
                                        eligible, metrics, request_body, selective_reason,
                                        valid_reply)


def reply(text, action="restore"):
    return {"text":text,"action":action,"ms":200.,
            "usage":{"prompt_tokens":50,"completion_tokens":12,
                     "prompt_cache_hit_tokens":0,"prompt_cache_miss_tokens":50}}


class DeepseekRepairTests(unittest.TestCase):
    def test_request_has_only_transcript_and_fixed_neutral_prompt(self):
        c = case("secret-id","live","private-slice","М И right?", "SECRET_REFERENCE",
                 target="SECRET_TARGET")
        req = request_body(c["text"])
        self.assertEqual(json.loads(req["messages"][1]["content"]),{"transcript":c["text"]})
        for secret in (c["id"],c["group"],c["ref"],c["target"]):
            self.assertNotIn(secret,json.dumps(req))
        self.assertEqual(req["thinking"],{"type":"disabled"})
        self.assertFalse(req["stream"])

    def test_matching_exercise_skips_selective_and_mismatch_does_not_grade(self):
        correct = case("1","control","test","Hi","Hi",target="Hi")
        self.assertEqual(selective_reason(correct),"matched_task")
        self.assertEqual(applied(correct,reply("Bye"),True),("Hi",False,False))
        wrong = case("2","control","test","Am I Alex","Am I Alex",target="I am Alex")
        self.assertEqual(selective_reason(wrong),"task_mismatch")
        self.assertEqual(applied(wrong,reply("I am Alex"),True),("I am Alex",True,True))
        self.assertEqual(metrics(wrong,"I am Alex")["false_accept"],1)

    def test_selective_mixed_and_no_claim_that_all_wrong_text_is_detected(self):
        c = case("3","control","mixed","Как переводится эм ай Alex?","Как переводится Am I Alex?")
        self.assertEqual(selective_reason(c),"mixed_script")
        c["text"]="Как переводится эм ай Алекс?"
        self.assertEqual(selective_reason(c),"native_or_translit")
        c["language"]="English"
        self.assertEqual(selective_reason(c),"script_label_mismatch")
        self.assertEqual(selective_reason(case("4","control","test","M I right","Am I right")),
                         "short_letter_fragment")
        self.assertEqual(selective_reason(case("5","control","test","Hello","Hello")),"direct")

    def test_no_request_on_empty_punctuation_or_foreign_script(self):
        for text in ("","...","你好","\ufffd","a"*1801):
            c = case("4","control","test",text,"Hi")
            self.assertFalse(eligible(c))
            self.assertEqual(applied(c,None,False),(text,False,False))
        for flags in ({"flat":True},{"failed":True}):
            self.assertFalse(eligible(case("5","control","test","Hello","Hello",**flags)))

    def test_strict_json_and_uncertain_preserve_origin(self):
        text = "М И right?"
        self.assertEqual(valid_reply(text,json.dumps({"action":"restore","transcript":"Am I right?"})),
                         {"action":"restore","text":"Am I right?"})
        for action in ("keep","uncertain"):
            self.assertEqual(valid_reply(text,json.dumps({"action":action,"transcript":text})),
                             {"action":action,"text":text})
        for bad in ("",None,"[]",'{"action":"restore","transcript":"你好"}',
                    '{"action":"restore","transcript":""}',
                    '{"action":"uncertain","transcript":"Am I right?"}',
                    '{"action":"keep","action":"restore","transcript":"Am I right?"}',
                    '{"action":"restore","transcript":"Hi","extra":1}'):
            self.assertEqual(valid_reply(text,bad),{"action":"invalid","text":text})
        self.assertEqual(valid_reply("Hi", '{"action":"restore","transcript":"hi!"}'),
                         {"action":"keep","text":"Hi"})

    def test_all_and_selective_same_reply_distinguish_repair_and_false_accept(self):
        a = case("a","live","mixed","М И right","Am I right",target="Am I right")
        b = case("b","control","grammar","Am I Alex","Am I Alex",target="I am Alex")
        c = case("c","control","skip","Bye","Bye",target="Bye")
        s = case("s","live","noise","", "",kind="noise",flat=True)
        res = {"a":reply("Am I right"),"b":reply("I am Alex"),"c":reply("Hi")}
        report = aggregate([a,b,c,s],res,3)
        self.assertTrue(report["complete"])
        m = report["summary"]["all"]["selective"]
        self.assertEqual(m["exact_gain"],1)
        self.assertEqual(m["exact_loss"],1)
        self.assertEqual(m["new_false_accept"],1)
        self.assertEqual(m["provisional"],2)
        self.assertEqual(m["called"],2)
        self.assertEqual(report["summary"]["all"]["all_text"]["exact_loss"],2)
        self.assertEqual(report["usage"]["selective_requests"],2)
        self.assertFalse(report["screen"]["selective"]["worth_acoustic_validation"])
        self.assertNotIn("Am I Alex",json.dumps(report))
        self.assertFalse(aggregate([a,b,c,s],{"a":res["a"]},1)["complete"])

    def test_controls_have_grammar_and_homophones(self):
        rows = controls()
        self.assertGreaterEqual(sum(bool(r["target"]) for r in rows),8)
        self.assertIn("letters_mi",{r["group"] for r in rows})
        self.assertGreaterEqual(sum(r["kind"]=="noise" for r in rows),3)


if __name__=="__main__":
    unittest.main()
