"""Без MLX, аудиокорпусов, браузера и модели."""
import sys
import unittest
from pathlib import Path
import numpy as np

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"scripts"))
from course_stt_edge_silence import prepare, KEEP, ADD, confusion, gate


class EdgeSilenceTests(unittest.TestCase):
    def test_only_exact_leading_zeros_removed(self):
        # Даже очень тихая ненулевая фонема и паузы внутри остаются побитово.
        speech=np.array([1/32768,0,.25,0,-.25,0,0],dtype=np.float32)
        original=np.concatenate([np.zeros(KEEP+14000,dtype=np.float32),speech])
        arms,meta=prepare(original)
        self.assertEqual(len(arms["original"]),len(original))
        np.testing.assert_array_equal(arms["cap_zeros"],original[14000:])
        np.testing.assert_array_equal(arms["cap_plus_600"][ADD:],arms["cap_zeros"])
        self.assertEqual(meta["removed_ms"],875.)
        self.assertEqual(arms["cap_zeros"][KEEP],speech[0])

    def test_short_lead_not_changed_and_tail_preserved(self):
        a=np.array([0,0,.00001,0,0,0],dtype=np.float32)
        arms,meta=prepare(a)
        np.testing.assert_array_equal(arms["cap_zeros"],a)
        self.assertEqual(meta["removed_ms"],0)
        np.testing.assert_array_equal(arms["cap_plus_600"][ADD:],a)

    def test_silence_is_not_changed_in_any_arm(self):
        a=np.zeros(20000,dtype=np.float32)
        arms,meta=prepare(a)
        self.assertTrue(meta["flat_zero"])
        for arm in arms.values():
            np.testing.assert_array_equal(arm,a)

    def test_categories_do_not_forgive_word_order_or_letters(self):
        self.assertEqual(confusion("Am I Alex","M I Alex"),"letters_m_i")
        self.assertEqual(confusion("Am I Alex","M A Alex"),"letters_m_a")
        self.assertEqual(confusion("Am I Alex","I am Alex"),"inverted_to_statement")
        self.assertEqual(confusion("M I Alex","Am I Alex"),"letters_to_words")
        self.assertEqual(confusion("Am I Sam?","Am I Alex"),"correct_prefix_other_error")
        self.assertEqual(gate([],False),"inconclusive")


if __name__=="__main__":
    unittest.main()
