"""Проверки правил отбора без сети, моделей и аудиофайлов."""
import sys
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"scripts"))
from course_stt_human_reference import classify_group, select, validated_audio_id, QUOTAS


class HumanReferenceTests(unittest.TestCase):
    def test_native_level_is_audio_author_metadata(self):
        self.assertEqual(classify_group("Am I late?","eng",{"eng":5}),"en_native_level/am_i")
        self.assertEqual(classify_group("I am late.","eng",{"eng":5}),"en_native_level/i_am")
        self.assertEqual(classify_group("I'm late.","eng",{"eng":5}),"en_native_level/im")
        self.assertEqual(classify_group("Can I go?","eng",{"eng":5}),"en_native_level/can_i")
        self.assertIsNone(classify_group("Am I late?","eng",{}))
        self.assertEqual(classify_group("Am I late?","eng",{"rus":5,"eng":2}),
                         "en_ru_native_level_learner/contrast")
        self.assertIsNone(classify_group("Am I late?","eng",{"rus":5,"eng":4}))
        self.assertIsNone(classify_group("Hi привет","eng",{"eng":5}))
        self.assertEqual(classify_group("Как дела?","rus",{"rus":5}),"ru_native_level/short")

    def test_diversity_and_limit_across_groups(self):
        group="en_native_level/am_i"
        def row(i,speaker,text):
            return dict(audio_id=str(i),audio_author=speaker,text=text,language="eng")
        pool=[row(i,"same",f"Am I word{i}?") for i in range(1,21)]
        pool.extend([row(21,"other","Am I late?"),row(22,"third","Am I late?"),
                     row(23,"fourth","Am I late?")])
        pool.append(row(24,"other","Am I late?"))
        # Letters/digits are irrelevant here: select receives already eligible rows.
        chosen,coverage=select({group:pool})
        self.assertLessEqual(len(chosen),QUOTAS[group])
        self.assertLessEqual(sum(r["audio_author"]=="same" for r in chosen),6)
        self.assertEqual(sum(r["text"]=="Am I late?" for r in chosen),2)
        self.assertEqual(len({r["audio_id"] for r in chosen}),len(chosen))
        self.assertGreaterEqual(coverage[group]["speaker_groups"],3)
        self.assertEqual(coverage["ru_native_level/short"]["selected"],0)

    def test_license_and_address_are_checked(self):
        r=dict(audio_id="123",audio_url="https://tatoeba.org/audio/download/123",audio_license="CC-BY 2.0 FR")
        self.assertEqual(validated_audio_id(r),"123")
        for bad in (dict(r,audio_license=""),dict(r,audio_id="../bad"),
                    dict(r,audio_url="https://other.invalid/file")):
            with self.assertRaises(ValueError):validated_audio_id(bad)


if __name__=="__main__":
    unittest.main()
