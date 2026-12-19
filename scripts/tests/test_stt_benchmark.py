import sys
from pathlib import Path
import unittest
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/"scripts"),str(ROOT)]
from stt_bench_metrics import score,summarize,distance

class BenchTests(unittest.TestCase):
    def case(self,reference,target,label,id="1"):
        return dict(id=id,reference=reference,target=target,label=label,source="control",category="word",
                    condition="clean",language="en",speaker="test",sha256=id,duration_s=1.)
    def test_numeric_and_dialect_normalization_not_fuzzy(self):
        for actual,ref in (("June 9th","June ninth"),("What color is it?","what colour is it")):
            r=score(self.case(ref,ref,"positive"),dict(status="ok",text=actual))
            self.assertTrue(r["normalized_exact"])
            self.assertTrue(r["accepted"])
            self.assertFalse(r["raw_exact"])
        for actual,ref in (("8","eat"),("right","write"),("comb","come"),("sheep","ship")):
            r=score(self.case(ref,ref,"positive"),dict(status="ok",text=actual))
            self.assertFalse(r["accepted"])
    def test_negative_error_does_not_count_as_rejection(self):
        negative=self.case("comb","come","negative")
        rows=[score(negative,dict(status="ok",text="come",seconds=.2)),
              score({**negative,"id":"2","sha256":"2"},dict(status="error",text=""))]
        result=summarize(rows)["overall"]
        self.assertEqual(result["false_accept"],1)
        self.assertEqual(result["negative_correct_reject"],0)
        self.assertEqual(result["engine_errors"],1)
    def test_silence_and_latency(self):
        a=self.case("",None,"transcribe")
        rows=[score(a,dict(status="ok",text="hello",cold=True,seconds=4)),
              score({**a,"id":"2","sha256":"2"},dict(status="ok",text="",seconds=.2)),
              score({**a,"id":"3","sha256":"3"},dict(status="error",text=""))]
        result=summarize(rows)["overall"]
        self.assertEqual(result["silence_correct"],1)
        self.assertEqual(result["silence_hallucinations"],1)
        self.assertEqual(result["median_s"],.2)
        self.assertIsNone(result["wer"])
    def test_edit_distance(self):
        self.assertEqual(distance(["i","am","fine"],["i","am","tired"]),1)

if __name__=="__main__":unittest.main()
