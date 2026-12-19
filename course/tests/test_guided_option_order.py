"""Ordering must not leak the first option as the answer."""
import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from guided_option_order import displayed_options


class GuidedOptionOrderTests(unittest.TestCase):
    def test_lower_level_order_and_empty_choices_preserved(self):
        for level in ("A0","A1","A2"):
            self.assertEqual(displayed_options(level,"task.1",["a","b","c"]),["a","b","c"])
        self.assertEqual(displayed_options("B1","task.1",[]),[])
        self.assertEqual(displayed_options("B1","task.1",["one"]),["one"])

    def test_stable_and_does_not_mutate_source(self):
        original=["First","Second","Third"]
        first=displayed_options("B1","b1.sample.01",original)
        self.assertCountEqual(first,original)
        self.assertEqual(first,displayed_options("B1","b1.sample.01",original))
        self.assertEqual(original,["First","Second","Third"])
        self.assertIsNot(first,original)

    def test_authored_first_option_does_not_always_appear_first(self):
        for level in ("B1","B2","C1"):
            positions={displayed_options(level,"task."+str(i),["correct","x","y"]).index("correct")
                       for i in range(60)}
            self.assertEqual(positions,{0,1,2})
