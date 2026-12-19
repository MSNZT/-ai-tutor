"""Проверки правил отбора без сети, моделей и аудиофайлов."""
import io
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"scripts"))
from course_stt_human_reference import classify_group, select, validated_audio_id, read_skills, QUOTAS


class HumanReferenceTests(unittest.TestCase):
    def test_mysql_multiline_details_are_not_profiles(self):
        # Экранированный LF, табуляция в описании, пустое описание,
        # литеральный обратный слеш в конце, конфликт и NULL.
        data = (
            "eng\t5\talice\tfirst line\\\n"
            "eng\t5\tfake\tlooks like a row\\\n"
            "end\twith tabs\n"
            "rus\t5\tbob\t\n"
            "eng\t2\tbob\n"
            "eng\t5\tcarol\tliteral slash\\\\\n"
            "eng\t5\tdan\t\n"
            "eng\t2\tdan\t\n"
            "eng\t5\t\\N\t\n"
            "eng\t\\N\tunknown\t\n"
            "bad line\n"
            "eng\t5\teof\tunfinished\\\n"
        ).encode("utf-8")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "user_languages.tar.bz2"
            with tarfile.open(path, "w:bz2") as archive:
                member = tarfile.TarInfo("user_languages.csv")
                member.size = len(data)
                archive.addfile(member, io.BytesIO(data))
            profiles, stats = read_skills(path)
        self.assertEqual(profiles, {
            "alice": {"eng": 5}, "bob": {"rus": 5, "eng": 2},
            "carol": {"eng": 5}, "dan": {"eng": None},
        })
        self.assertEqual(stats["continuation_lines"], 2)
        self.assertEqual(stats["malformed_rows"], 1)
        self.assertEqual(stats["unknown_target_level"], 1)
        self.assertEqual(stats["incomplete_records"], 1)
        self.assertEqual(stats["eng_native_level_accounts"], 2)
        self.assertEqual(stats["rus_native_level_accounts"], 1)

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
