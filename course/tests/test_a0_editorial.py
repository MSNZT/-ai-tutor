"""Pin the editorial contracts without claiming acoustic validation."""
import json
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]

def load(path):
    return json.loads((ROOT/path).read_text(encoding="utf-8"))

class A0EditorialTests(unittest.TestCase):
    def test_th_contrast_is_minimal_and_cues_agree(self):
        audio=load("authoring/audio/a0.json")
        r=next(r for r in audio["records"] if r["outcome_id"]=="en.a0.phonology.02.o01")
        for task,word in zip(r["tasks"],("Teeth.","Teethe.")):
            self.assertIn("teeth/teethe",task["prompt"])
            self.assertEqual(task["segments"][0]["text"],word)
            self.assertIn(word.lower().rstrip("."),task["criterion"])
        pub=load("assessments/checkpoints/a0.json")
        key=load("scoring/checkpoints/a0.json")
        t=next(t for t in pub["tasks"] if t["outcome_id"]=="en.a0.phonology.02.o01")
        k=next(k for k in key["keys"] if k["task_id"]==t["id"])
        self.assertIn("teeth/teethe",t["stimulus"])
        self.assertEqual(k["segments"][0]["text"],"Teethe.")
        delayed=load("scoring/remaining_delayed.json")
        k=next(k for k in delayed["keys"] if k["outcome_id"]=="en.a0.phonology.02.o01")
        self.assertTrue(k["segments"][0]["text"].startswith("Teeth."))
        self.assertTrue(k["criterion"].startswith("teeth;"))
        self.assertNotIn("segments",t)

    def test_contraction_explanations_and_production_cues(self):
        src=load("authoring/lexis/a0.json")
        r=next(r for r in src["records"] if r["outcome_id"]=="en.a0.lexis.04.o01")
        self.assertEqual(len(r["senses"]),11)
        for sense in r["senses"]:
            self.assertTrue(sense["meaning_ru"].startswith("сокращение "))
            self.assertTrue(sense["production_cue_ru"].startswith("сократи "))
        self.assertNotIn("я есть",r["senses"][0]["meaning_ru"])

    def test_demonstrative_correction_specifies_number(self):
        src=load("authoring/grammar/a0.json")
        r=next(r for r in src["records"] if r["outcome_id"]=="en.a0.grammar.04.o03")
        task=next(t for t in r["tasks"] if t["phase"]=="contrast")
        self.assertIn("одной сумке",task["prompt"])
        self.assertIn("нескольких машинах",task["prompt"])
        self.assertEqual(task["reference"],"This is a bag; those are cars.")


    def test_multi_example_spoken_instructions_identify_the_target(self):
        patches=load("authoring/lessons/step_presentation.json")["steps"]
        instruction=patches["repair_meaning.01"]["instruction"]
        self.assertIn("Present Simple",instruction)
        self.assertIn("do not",instruction)
        self.assertRegex(instruction.casefold(),r"вс[яю] фраз[ау]")
        self.assertRegex(instruction.casefold(),r"повтори (?:её|всю фразу)")
        self.assertIn("весь вопрос",patches["yesno.04"]["instruction"])
        self.assertIn("оба английских слова",patches["one_object.01"]["instruction"])
        self.assertIn("оба слова",patches["say_contrasts.04"]["instruction"])

    def test_word_order_overview_and_receptive_instruction_are_distinct(self):
        overview=load("content/a0/grammar/01.json")
        examples=next(s["examples"] for s in overview["steps"] if s["type"]=="example")
        self.assertIn("We like tea. — Мы любим чай.",examples)
        self.assertFalse(any("She likes" in x for x in examples))
        self.assertNotIn("It's raining",overview["reference_cards"][0]["text"])
        self.assertNotIn("Commands normally",overview["reference_cards"][0]["text"])
        patches=load("authoring/lessons/step_presentation.json")["steps"]
        instruction=patches["recognize_actions.01"]["instruction"]
        self.assertIn("повелительное наклонение",instruction)
        self.assertIn("Read a book!",instruction)
        self.assertIn("Present Simple",patches["people.05"]["instruction"])

    def test_number_bank_and_household_bank_are_not_single_lessons(self):
        numbers=load("content/a0/lexis/02-o01.json")
        household=load("content/a0/lexis/03-o01.json")
        self.assertEqual(sum(s["pos"]=="number" for s in numbers["senses"]),101)
        self.assertIn("72 числа",numbers["instructions"])
        self.assertIn("не 101 новое слово",numbers["limits"])
        self.assertEqual(len(household["senses"]),151)
        self.assertIn("бытовое расширение",household["title"])
        self.assertIn("Основные тематические пакеты",household["instructions"])
        self.assertIn("дополнительной библиотеке",household["instructions"])

    def test_a0_primary_bank_inventory_and_diagnostic_pairs(self):
        manifest=load("manifest.json")
        materials=[m for m in manifest["materials"]
                   if m["id"].startswith("material.en.a0.")
                   and m["kind"] in {"grammar_unit","lexical_unit","skill_case","audio_unit"}]
        practice=[t for m in materials for t in load(m["path"])["tasks"]]
        recognition=[t for t in load(manifest["grammar_recognition"]["public_path"])["tasks"]
                     if t["outcome_id"].startswith("en.a0.")]
        ids=[t["id"] for t in practice+recognition]
        # EC-51 and EC-55 introduced 164 productive A0 headwords, two tasks each.
        self.assertEqual(len(ids),1141)
        self.assertEqual(len(set(ids)),1141)
        initial=[t for m in manifest["assessments"] if m["id"].startswith("assessment.en.a0.")
                 for t in load(m["path"])["tasks"]]
        checkpoint=next(m for m in manifest["checkpoint_banks"] if m["level"]=="A0")
        initial+=load(checkpoint["path"])["tasks"]
        delayed=[t for bank in ("grammar_delayed","lexis_delayed","reading_delayed",
                                "writing_delayed","remaining_delayed")
                 for t in load(manifest[bank]["path"])["tasks"]
                 if t["outcome_id"].startswith("en.a0.")]
        self.assertEqual(len(initial),57)
        self.assertEqual(len(delayed),57)
        self.assertEqual({t["outcome_id"] for t in initial},
                         {t["outcome_id"] for t in delayed})
        self.assertEqual(len({t["outcome_id"] for t in initial}),57)

    def test_edited_a0_prompts_match_sources_and_manifest_hashes(self):
        import hashlib
        manifest=load("manifest.json")
        index={m["id"]:m for m in manifest["materials"]}
        for source,suffix in (("grammar/a0.json","unit"),
                              ("skills/a0_reading_writing.json","case"),
                              ("skills/a0_interaction.json","case"),
                              ("audio/a0.json","audio")):
            for record in load("authoring/"+source)["records"]:
                entry=index["material."+record["outcome_id"]+"."+suffix]
                raw=(ROOT/entry["path"]).read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(),entry["sha256"])
                unit=json.loads(raw)
                self.assertEqual([t["prompt"] for t in unit["tasks"]],
                                 [t["prompt"] for t in record["tasks"]])
        task=next(t for t in load(manifest["grammar_delayed"]["path"])["tasks"]
                  if t["outcome_id"]=="en.a0.grammar.04.o04")
        self.assertIn("ручка принадлежит тебе",task["prompt"])
        self.assertIn("книга — собеседнику",task["prompt"])
        task=next(t for t in load(manifest["writing_delayed"]["path"])["tasks"]
                  if t["outcome_id"]=="en.a0.writing.01.o02")
        self.assertIn("все четыре сведения",task["prompt"])


    def test_delayed_lexical_review_is_distinct_and_has_all_senses(self):
        import hashlib
        manifest=load("manifest.json")
        entry=next(e for e in manifest["lexical_review_banks"] if e["level"]=="A0")
        raw=(ROOT/entry["path"]).read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),entry["sha256"])
        tasks=json.loads(raw)["tasks"]
        source=load("authoring/lexis/review_a0.json")["records"]
        self.assertEqual(source,[{"sense_id":t["sense_id"],"context":t["prompt"]} for t in tasks])
        self.assertEqual(len({t["sense_id"] for t in tasks}),478)
        numbers=[t for t in tasks if t["prompt"].startswith("На карточке указан номер ")]
        self.assertEqual(len(numbers),101)
        self.assertEqual({int(t["prompt"].split()[4].rstrip(".")) for t in numbers},set(range(101)))
        self.assertTrue(all(t["assistance"]=="none" and t["evidence_candidate"]=="delayed_recall" for t in tasks))
        self.assertTrue(all("___" in t["prompt"] for t in tasks if t not in numbers))

if __name__=="__main__":
    unittest.main()
