"""Контракты генератора интерпретаций; без API, аудио и MLX."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from course_stt_deepseek_hypotheses import body, parse, evaluate, report
from course_stt_deepseek_repair import case


class HypothesesTests(unittest.TestCase):
    def test_blind_request(self):
        c=case("hidden","live","private","М И right","SECRET_REFERENCE",target="SECRET_TARGET")
        req=body(c["text"])
        self.assertEqual(json.loads(req["messages"][1]["content"]),{"transcript":c["text"]})
        for secret in (c["id"],c["group"],c["ref"],c["target"]):
            self.assertNotIn(secret,json.dumps(req))

    def test_candidate_set_preserves_origin_and_rejects_bad_json(self):
        text="М И right"
        r=parse(text,'{"best":"Am I right","alternatives":["М И right","Am I right?","M I right"]}')
        self.assertTrue(r["invalid"]) # more than 2 alternatives
        r=parse(text,'{"best":"Am I right","alternatives":["М И right","M I right"]}')
        self.assertEqual(r,dict(best="Am I right",alternatives=["M I right"],invalid=False))
        for bad in (None,"",'{"best":"你好","alternatives":[]}',
                    '{"best":"Hello","alternatives":[null]}',
                    '{"best":"Hello","best":"Hi","alternatives":[]}'):
            self.assertEqual(parse(text,bad),dict(best=text,alternatives=[],invalid=True))

    def test_alternative_is_not_best_or_acoustic_evidence(self):
        c=case("a","live","mixed","М И right","Am I right",target="Am I right")
        r=dict(best=c["text"],alternatives=["Am I right"],invalid=False,ms=120)
        m=evaluate(c,r,True)
        self.assertEqual(m["exact_gain"],0)
        self.assertEqual(m["any_exact_recovery"],1)
        self.assertEqual(m["exact"],0)
        self.assertEqual(m["additional"],1)

    def test_preserving_wrong_word_order_and_oracle_risk(self):
        c=case("b","control","grammar","Am I Alex","Am I Alex",target="I am Alex")
        r=dict(best="I am Alex",alternatives=[],invalid=False,ms=150)
        m=evaluate(c,r,True)
        self.assertEqual(m["exact_loss"],1)
        self.assertEqual(m["any_exact"],1)
        self.assertEqual(m["new_false_accept"],1)
        self.assertEqual(m["any_new_false_accept"],1)

    def test_report_paired_and_no_raw_text(self):
        c=case("a","live","mixed","М И right","Am I right",target="Am I right")
        c2=case("b","control","test","Hello","Hello",target="Hello")
        silence=case("noise","live","noise","","",kind="noise",flat=True)
        a=dict(best="Am I right",alternatives=[],invalid=False,ms=400,usage=None)
        b=dict(best="Bye",alternatives=[],invalid=False,ms=200,usage=None)
        result=report([c,c2,silence],{"a":a,"b":b},2)
        self.assertTrue(result["complete"])
        self.assertEqual(result["summary"]["all"]["selective"]["exact"],2)
        self.assertEqual(result["summary"]["all"]["all_text"]["exact"],1)
        self.assertEqual(result["summary"]["all"]["all_text"]["any_exact"],2)
        self.assertNotIn(c["ref"],json.dumps(result))
        self.assertFalse(report([c,c2,silence],{"a":a},1)["complete"])


if __name__=="__main__":
    unittest.main()
