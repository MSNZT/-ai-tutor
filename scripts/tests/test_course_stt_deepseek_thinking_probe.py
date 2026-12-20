"""Контракты парного сравнения, без API и моделей."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from course_stt_deepseek_thinking_probe import body, parse, report
from course_stt_deepseek_repair import case


class ThinkingProbeTests(unittest.TestCase):
    def test_only_mode_differs_in_blind_prompt(self):
        c=case("hidden","live","private","М И right?","SECRET_REFERENCE",target="SECRET_TARGET")
        a,b=(body(c["text"],m) for m in ("flash","thinking"))
        self.assertEqual(a["messages"],b["messages"])
        self.assertEqual(a["messages"][1]["content"],c["text"])
        self.assertEqual(a["model"],b["model"])
        self.assertEqual(a["max_tokens"],b["max_tokens"])
        self.assertEqual(a["thinking"],{"type":"disabled"})
        self.assertEqual(b["thinking"],{"type":"enabled"})
        self.assertEqual(b["reasoning_effort"],"high")

    def test_failure_retains_original(self):
        raw="М И right?"
        self.assertEqual(parse(raw,"Am I right?","stop")["text"],"Am I right?")
        for content,finish in ((None,"stop"),("","stop"),("Hi","length"),("Hi\nExplanation","stop")):
            r=parse(raw,content,finish)
            self.assertTrue(r["invalid"])
            self.assertEqual(r["text"],raw)

    def test_just_paired_results_and_wrong_answer_risk(self):
        c=case("c","control","letters","M I right?","M I right?",target="Am I right?")
        ok=dict(text=c["text"],invalid=False,finish="stop",ms=100,usage=None)
        bad=dict(text="Am I right?",invalid=False,finish="stop",ms=200,usage=None)
        partial=report([c],{"c":{"flash":ok}},1)
        self.assertFalse(partial["complete"])
        self.assertEqual(partial["paired"],0)
        data=report([c],{"c":{"flash":ok,"thinking":bad}},2)
        self.assertTrue(data["complete"])
        self.assertEqual(data["summary"]["all"]["flash"]["exact"],1)
        self.assertEqual(data["summary"]["all"]["thinking"]["exact_loss"],1)
        self.assertEqual(data["summary"]["all"]["thinking"]["new_false_accept"],1)
        self.assertEqual(data["summary"]["all"]["thinking"]["api_p95_ms"],200)


if __name__=="__main__":
    unittest.main()
