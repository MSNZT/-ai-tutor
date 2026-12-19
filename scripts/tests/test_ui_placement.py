import unittest
from course.ui_placement import GROUPS,public_questions,recommend

class PlacementTests(unittest.TestCase):
    def test_scope_and_private_keys(self):
        questions=public_questions()
        self.assertEqual(len(questions),15)
        self.assertTrue(all(set(q)=={"id","prompt","options"} for q in questions))
        self.assertEqual(len({q["id"] for q in questions}),15)
        empty={q["id"]:-1 for q in questions}
        self.assertEqual(recommend(empty),{"level":"A0","scope":"reading_grammar","provisional":True})
        full={f"{i}-{j}":key for i,group in enumerate(GROUPS) for j,(_,_,key) in enumerate(group)}
        self.assertEqual(recommend(full)["level"],"B2")
        full["1-0"]=-1
        self.assertEqual(recommend(full)["level"],"A1")
        with self.assertRaises(ValueError):recommend({})
        full["0-0"]=True
        with self.assertRaises(ValueError):recommend(full)
