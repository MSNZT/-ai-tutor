import sys
import hashlib
import json
import re
from pathlib import Path
import shutil
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import validate as module
from reader import CoursePackage

class TestCourseValidator(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for name in ("manifest.json", "standard.json", "outcomes.json", "legacy_inventory.json", "legacy_crosswalk.json", "outcome_policy.json", "trajectory.json"):
            shutil.copy(ROOT / name, self.root / name)
        shutil.copytree(ROOT / "content", self.root / "content")
        shutil.copytree(ROOT / "scoring", self.root / "scoring")
        shutil.copytree(ROOT / "assessments", self.root / "assessments")
        shutil.copytree(ROOT / "authoring" / "lessons", self.root / "authoring" / "lessons")
        for path in ROOT.glob("*.py"):
            shutil.copy(path,self.root/path.name)

    def edit(self, name, fn):
        path = self.root / name
        data = json.loads(path.read_text(encoding="utf-8"))
        fn(data)
        path.write_text(json.dumps(data), encoding="utf-8")

    def test_draft_valid_but_not_releasable(self):
        errors, count = module.validate(self.root)
        self.assertEqual(errors, [])
        self.assertEqual(count, 499)
        self.assertTrue(module.validate(self.root, True)[0])

    def test_remaining_delayed_rejects_reused_audio_even_with_updated_digest(self):
        manifest=module.load(self.root,"manifest.json")
        entry=manifest["remaining_delayed"]
        path=self.root/entry["scoring_path"]
        original=path.read_bytes()
        for task_id,duplicate in (
                ("delayed.en.a0.listening.02.o02.v1","Where are you?"),
                ("delayed.en.a0.phonology.01.o02.v1","Come.")):
            with self.subTest(task_id=task_id):
                bank=json.loads(original)
                key=next(k for k in bank["keys"] if k["task_id"]==task_id)
                key["segments"][0]["text"]=duplicate
                path.write_text(json.dumps(bank,ensure_ascii=False),encoding="utf-8")
                digest=hashlib.sha256(path.read_bytes()).hexdigest()
                self.edit("manifest.json",lambda d:d["remaining_delayed"].update(scoring_sha256=digest))
                errors,_=module.validate(self.root)
                self.assertIn("invalid remaining delayed bank: Reused remaining audio script: "+task_id,errors)

    def test_released_flag_cannot_bypass(self):
        self.edit("manifest.json", lambda d: d.update(status="released"))
        self.assertTrue(module.validate(self.root)[0])

    def test_missing_domain(self):
        self.edit("standard.json", lambda d: d.update(objectives=[o for o in d["objectives"] if not (o["level"]=="A0" and o["domain"]=="listening")]))
        self.assertIn("missing/unknown level-domain coverage", module.validate(self.root)[0])

    def test_duplicate_id(self):
        self.edit("standard.json", lambda d: d["objectives"].append(d["objectives"][0]))
        self.assertTrue(any("duplicate objective" in e for e in module.validate(self.root)[0]))

    def test_fake_gate(self):
        self.edit("manifest.json", lambda d: d["release_gates"]["A0"]["coverage"].update(status="passed"))
        self.assertTrue(any("lacks evidence" in e for e in module.validate(self.root)[0]))

    def test_arbitrary_existing_file_is_not_review_evidence(self):
        self.edit("manifest.json",lambda d:d["release_gates"]["A0"]["coverage"].update(status="passed",evidence=["standard.json"]))
        errors,_=module.validate(self.root)
        self.assertTrue(any("Invalid release evidence schema" in e for e in errors))

    def test_review_evidence_pins_subject_and_artifact(self):
        from release_evidence import subject_hash,check_evidence,digest
        manifest=module.load(self.root,"manifest.json")
        artifact=self.root/"fixture-review.txt"
        artifact.write_text("Test fixture only; not real course review.",encoding="utf-8")
        rel="fixture-evidence.json"
        record={"schema_version":1,"course_version":manifest["version"],
                "subject_sha256":subject_hash(self.root,manifest,module.read),
                "level":"A0","gate":"coverage","result":"passed","reviewer":"Fixture",
                "reviewed_on":"2026-01-01","implementation_revision":"a"*40,
                "artifacts":[{"path":artifact.name,"sha256":digest(artifact.read_bytes()),"description":"Fixture"}]}
        (self.root/rel).write_text(json.dumps(record),encoding="utf-8")
        self.assertTrue(check_evidence(self.root,manifest,"A0","coverage",rel,module.read))
        with self.assertRaisesRegex(ValueError,"scope"):
            check_evidence(self.root,manifest,"A1","coverage",rel,module.read)
        artifact.write_text("Changed fixture",encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"changed review artifact"):
            check_evidence(self.root,manifest,"A0","coverage",rel,module.read)
        self.edit("outcome_policy.json",lambda d:d.update(notes="Changed subject"))
        with self.assertRaisesRegex(ValueError,"subject mismatch"):
            check_evidence(self.root,manifest,"A0","coverage",rel,module.read)

    def test_release_requires_all_guided_phases_and_not_direct_group_forms(self):
        full_errors,_=module.validate(self.root,True)
        route_error="release requires guided routes for all trajectory phases"
        self.assertNotIn(route_error,full_errors)
        self.edit("authoring/lessons/index.json",lambda d:d["routes"].pop())
        errors,_=module.validate(self.root,True)
        self.assertIn(route_error,errors)
        self.assertTrue(any("unvalidated objective group" in e for e in errors))
        self.assertTrue(any("unvalidated/uncovered atomic outcome" in e for e in errors))

    def test_missing_reference(self):
        self.edit("standard.json", lambda d: d["objectives"][0]["materials"].append("missing"))
        self.assertTrue(any("broken materials" in e for e in module.validate(self.root)[0]))

    def test_missing_atomic_group(self):
        def remove(data):
            group = data["outcomes"][0]["group_id"]
            data["outcomes"] = [o for o in data["outcomes"] if o["group_id"] != group]
        self.edit("outcomes.json", remove)
        self.assertIn("missing/unknown atomic outcome groups", module.validate(self.root)[0])

    def test_missing_legacy_mapping(self):
        self.edit("legacy_crosswalk.json", lambda d: d["links"].pop())
        self.assertIn("missing/unknown legacy crosswalk IDs", module.validate(self.root)[0])

    def test_missing_policy_entry(self):
        self.edit("outcome_policy.json", lambda d: d["entries"].pop())
        self.assertIn("missing/unknown outcome policy IDs", module.validate(self.root)[0])

    def test_prerequisite_cycle(self):
        def cycle(d):
            a, b = d["entries"][:2]
            a["hard_prerequisites"] = [b["outcome_id"]]
            b["hard_prerequisites"] = [a["outcome_id"]]
        self.edit("outcome_policy.json", cycle)
        with self.assertRaisesRegex(ValueError, "cycle"):
            module.validate(self.root)

    def test_material_hash(self):
        m = module.load(self.root, "manifest.json")["materials"][0]
        path = self.root / m["path"]
        path.write_text(path.read_text(encoding="utf-8") + " ", encoding="utf-8")
        self.assertTrue(any("hash mismatch" in e for e in module.validate(self.root)[0]))

    def test_payload_index_mismatch_even_with_valid_hash(self):
        m = module.load(self.root, "manifest.json")["materials"][0]
        self.edit(m["path"], lambda d: d.update(revision=99))
        digest = hashlib.sha256((self.root / m["path"]).read_bytes()).hexdigest()
        self.edit("manifest.json", lambda d: d["materials"][0].update(sha256=digest))
        self.assertTrue(any("payload/index mismatch: revision" in e for e in module.validate(self.root)[0]))

    def test_reader_requires_explicit_draft(self):
        with self.assertRaisesRegex(ValueError, "Unreleased"):
            CoursePackage(self.root)

    def test_reader_portable_and_coverage_honest(self):
        p = CoursePackage(self.root, allow_draft=True)
        self.assertEqual(len(p.list_materials()), 406)
        self.assertEqual(len(p.outcomes()), 371)
        c = p.coverage()["levels"]
        self.assertEqual(sum(d["groups_with_any_material"] for l in c.values() for d in l["domains"].values()), 35)
        self.assertEqual(sum(d["outcomes_with_direct_material"] for l in c.values() for d in l["domains"].values()), 371)
        self.assertEqual(sum(l["gates_passed"] for l in c.values()), 0)
        self.assertEqual(sum(d["outcomes_with_assessment"] for l in c.values() for d in l["domains"].values()), 108)
        material = p.material(p.list_materials("A0")[0]["id"])
        self.assertNotIn("reference_cards", material)
        self.assertIn("steps", material)

    def test_reader_detects_modified_material(self):
        p = CoursePackage(self.root, allow_draft=True)
        m = p.list_materials()[0]
        path = self.root / m["path"]
        path.write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "changed"):
            p.material(m["id"])

    def test_all_grammar_units_and_keys(self):
        p = CoursePackage(self.root, allow_draft=True)
        units = [m for m in p.list_materials() if m["kind"] == "grammar_unit"]
        self.assertEqual(len(units), 134)
        ids = set()
        for u in units:
            tasks = p.list_tasks(u["id"])
            expected = ["recognition", "controlled", "transfer", "retention"]
            if u["id"].startswith(("material.en.a0.", "material.en.a1.", "material.en.a2.", "material.en.b1.", "material.en.b2.", "material.en.c1.")):
                expected = ["recognition", "controlled", "contrast", "transfer", "application", "retention"]
                steps = p.material(u["id"])["steps"]
                self.assertEqual([s["type"] for s in steps], ["meaning", "form", "contrast", "example", "pitfall"])
                self.assertEqual(len(steps[3]["examples"]), 2)
            self.assertEqual([t["phase"] for t in tasks], expected)
            for task in tasks:
                self.assertNotIn("reference_answers", task)
                self.assertNotIn("criterion", task)
                self.assertNotIn("correct_index", task)
                if task["format"] in ("choice", "selection_text") and task["phase"] in ("recognition", "controlled"):
                    self.assertEqual(task["evidence_candidate"], "recognition")
                ids.add(task["id"])
            self.assertNotIn("tasks", p.material(u["id"]))
        self.assertEqual(len(ids), 804)

    def test_scoring_key_hash(self):
        entry = module.load(self.root, "manifest.json")["scoring_keys"][0]
        path = self.root / entry["path"]
        path.write_text(path.read_text(encoding="utf-8") + " ", encoding="utf-8")
        self.assertTrue(any("scoring key hash mismatch" in e for e in module.validate(self.root)[0]))

    def test_missing_scoring_key_even_with_valid_hash(self):
        entry = module.load(self.root, "manifest.json")["scoring_keys"][0]
        self.edit(entry["path"], lambda d: d["keys"].pop())
        digest = hashlib.sha256((self.root / entry["path"]).read_bytes()).hexdigest()
        self.edit("manifest.json", lambda d: d["scoring_keys"][0].update(sha256=digest))
        self.assertIn("missing/unknown grammar scoring keys", module.validate(self.root)[0])

    def test_public_answer_field_rejected(self):
        entry = next(m for m in module.load(self.root, "manifest.json")["materials"] if m["kind"] == "grammar_unit")
        self.edit(entry["path"], lambda d: d["tasks"][0].update(reference_answers=["leak"]))
        digest = hashlib.sha256((self.root / entry["path"]).read_bytes()).hexdigest()
        self.edit("manifest.json", lambda d: next(m for m in d["materials"] if m["id"] == entry["id"]).update(sha256=digest))
        self.assertTrue(any("no scoring data allowed" in e for e in module.validate(self.root)[0]))

    def test_recognition_key_corruption(self):
        entry = module.load(self.root, "manifest.json")["grammar_recognition"]
        self.edit(entry["key_path"], lambda d: d["keys"][0].update(correct_index=7))
        digest = hashlib.sha256((self.root / entry["key_path"]).read_bytes()).hexdigest()
        self.edit("manifest.json", lambda d: d["grammar_recognition"].update(key_sha256=digest))
        self.assertTrue(any("invalid recognition key" in e for e in module.validate(self.root)[0]))

    def test_recognition_public_key_leak(self):
        entry = module.load(self.root, "manifest.json")["grammar_recognition"]
        self.edit(entry["public_path"], lambda d: d["tasks"][0].update(correct_index=0))
        digest = hashlib.sha256((self.root / entry["public_path"]).read_bytes()).hexdigest()
        self.edit("manifest.json", lambda d: d["grammar_recognition"].update(public_sha256=digest))
        self.assertIn("invalid recognition public fields", module.validate(self.root)[0])

    def test_lexical_inventory(self):
        p = CoursePackage(self.root, allow_draft=True)
        report = p.lexical_inventory()
        self.assertEqual(report["distinct_forms"], 3111)
        self.assertEqual(report["distinct_nonnumber_forms"], 3010)
        self.assertEqual(report["repeated_forms"], 41)
        inventory = report["levels"]
        self.assertEqual(sum(row["units"] for row in inventory.values()), 57)
        self.assertEqual(sum(row["sense_records"] for row in inventory.values()), 3159)
        self.assertEqual(sum(row["tasks"] for row in inventory.values()), 6279)
        units = [m for m in p.list_materials() if m["kind"] == "lexical_unit"]
        for entry in units:
            lesson = p.material(entry["id"])
            self.assertNotIn("tasks", lesson)
            tasks = p.list_tasks(entry["id"])
            for task in tasks:
                self.assertNotIn("reference", task)
                self.assertNotIn("criterion", task)
                self.assertNotIn("meaning_ru", task)
        numbers = [s for s in p.material("material.en.a0.lexis.02.o01.unit")["senses"] if s["pos"] == "number"]
        self.assertEqual({int(s["meaning_ru"]) if s["meaning_ru"].isdigit() else {"ноль":0,"десять":10,"двадцать":20,"сто":100}[s["meaning_ru"]] for s in numbers}, set(range(101)))

    def test_number_recognition_does_not_show_digits(self):
        p = CoursePackage(self.root, allow_draft=True)
        iid = "material.en.a0.lexis.02.o01.unit"
        material = p.material(iid)
        self.assertEqual([x["letter"] for x in material["alphabet_reference"]], list("ABCDEFGHIJKLMNOPQRSTUVWXYZ"))
        number_ids = {s["id"] for s in material["senses"] if s["pos"] == "number"}
        tasks = [t for t in p.list_tasks(iid) if t["phase"] == "recognition" and t["sense_id"] in number_ids]
        self.assertEqual(len(tasks), 101)
        for t in tasks:
            self.assertFalse(any(c.isdigit() for c in t["prompt"]))
        self.assertNotIn("tasks", material)

    def test_lexical_production_does_not_show_reference(self):
        manifest = module.load(self.root, "manifest.json")
        keys = {}
        for entry in manifest["lexical_scoring"]:
            keys.update({k["task_id"]: k["reference"] for k in module.load(self.root, entry["path"])["keys"]})
        p = CoursePackage(self.root, allow_draft=True)
        for entry in p.list_materials():
            if entry["kind"] != "lexical_unit":
                continue
            for task in p.list_tasks(entry["id"]):
                if task["phase"] != "production":
                    continue
                pattern = r"(?<![A-Za-z])" + re.escape(keys[task["id"]]) + r"(?![A-Za-z])"
                self.assertIsNone(re.search(pattern, task["prompt"], re.IGNORECASE), task["id"])
        for entry in manifest["lexical_review_banks"]:
            review_keys={k["task_id"]:k["reference"] for k in module.load(self.root,entry["scoring_path"])["keys"]}
            for task in module.load(self.root,entry["path"])["tasks"]:
                if task["phase"]=="production":
                    pattern=r"(?<![A-Za-z])"+re.escape(review_keys[task["id"]])+r"(?![A-Za-z])"
                    self.assertIsNone(re.search(pattern,task["prompt"],re.IGNORECASE),task["id"])

    def test_lexical_missing_key_even_with_valid_hash(self):
        entry = module.load(self.root, "manifest.json")["lexical_scoring"][0]
        self.edit(entry["path"], lambda d: d["keys"].pop())
        digest = hashlib.sha256((self.root / entry["path"]).read_bytes()).hexdigest()
        self.edit("manifest.json", lambda d: d["lexical_scoring"][0].update(sha256=digest))
        self.assertIn("missing/unknown lexical scoring keys", module.validate(self.root)[0])

    def test_lexical_public_leak(self):
        entry = next(m for m in module.load(self.root, "manifest.json")["materials"] if m["kind"] == "lexical_unit")
        self.edit(entry["path"], lambda d: d["tasks"][0].update(reference="leak"))
        digest = hashlib.sha256((self.root / entry["path"]).read_bytes()).hexdigest()
        self.edit("manifest.json", lambda d: next(m for m in d["materials"] if m["id"] == entry["id"]).update(sha256=digest))
        self.assertTrue(any("invalid lexical public task fields" in e for e in module.validate(self.root)[0]))

    def test_skill_cases_all_domains_and_levels(self):
        p = CoursePackage(self.root, allow_draft=True)
        units = [m for m in p.list_materials() if m["kind"] == "skill_case"]
        self.assertEqual(len(units), 123)
        expected = {"reading":31,"writing":20,"speaking":31,"pragmatics":28,"integration":13}
        counts = {d:0 for d in expected}
        ids = set()
        for u in units:
            lesson = p.material(u["id"])
            counts[lesson["domain"]] += 1
            self.assertNotIn("tasks", lesson)
            self.assertNotIn("private_context", lesson)
            for task in p.list_tasks(u["id"]):
                self.assertNotIn("criterion", task)
                self.assertNotIn("reference", task)
                self.assertNotIn("audio_script", task)
                if lesson["domain"] == "speaking":
                    self.assertEqual(task["modality"], "speech")
                    self.assertEqual(task["availability"], "requires_speech_runtime")
                if task["modality"] == "audio_to_text":
                    self.assertEqual(task["availability"], "awaiting_audio_asset")
                ids.add(task["id"])
        self.assertEqual(counts, expected)
        self.assertEqual(len(ids), 362)
        for u in units:
            lesson=p.material(u["id"])
            if lesson["domain"] in ("reading","writing","speaking","pragmatics"):
                tasks=p.list_tasks(u["id"])
                self.assertEqual(len(tasks),3)
                self.assertNotEqual(tasks[2]["stimulus"],lesson["stimulus"])
                self.assertEqual(tasks[2]["assistance"],"none")

    def test_integration_teaching_and_transfer(self):
        p = CoursePackage(self.root, allow_draft=True)
        counts = {"text_ready": 0, "requires_speech_runtime": 0, "awaiting_audio_asset": 0}
        for u in p.list_materials():
            if u["kind"] != "skill_case":
                continue
            lesson = p.material(u["id"])
            if lesson["domain"] != "integration":
                continue
            self.assertGreater(len(lesson["instructions"]), 150)
            tasks = p.list_tasks(u["id"])
            if len(tasks) == 3:
                self.assertEqual(tasks[2]["assistance"], "none")
                self.assertNotEqual(tasks[2]["stimulus"], lesson["stimulus"])
                self.assertNotEqual(tasks[2]["availability"], "awaiting_audio_asset")
                counts[tasks[2]["availability"]] += 1
            else:
                self.assertEqual(len(tasks), 2)
                counts[tasks[0]["availability"]] += 1 if tasks[0]["availability"] == "awaiting_audio_asset" else 0
        self.assertEqual(counts, {"text_ready": 3, "requires_speech_runtime": 3, "awaiting_audio_asset": 5})

    def test_skill_missing_key(self):
        e = module.load(self.root, "manifest.json")["skill_scoring"][0]
        self.edit(e["path"], lambda d: d["keys"].pop())
        digest = hashlib.sha256((self.root / e["path"]).read_bytes()).hexdigest()
        self.edit("manifest.json", lambda d: d["skill_scoring"][0].update(sha256=digest))
        self.assertIn("missing/unknown skill scoring keys", module.validate(self.root)[0])

    def test_skill_private_context_leak(self):
        e = next(m for m in module.load(self.root, "manifest.json")["materials"] if m["kind"] == "skill_case")
        self.edit(e["path"], lambda d: d.update(private_context="hidden"))
        digest = hashlib.sha256((self.root / e["path"]).read_bytes()).hexdigest()
        self.edit("manifest.json", lambda d: next(m for m in d["materials"] if m["id"] == e["id"]).update(sha256=digest))
        self.assertTrue(any("invalid skill public fields" in x for x in module.validate(self.root)[0]))

    def test_missing_private_context(self):
        e = module.load(self.root, "manifest.json")["skill_scoring"][0]
        self.edit(e["path"], lambda d: d["contexts"].pop())
        digest = hashlib.sha256((self.root / e["path"]).read_bytes()).hexdigest()
        self.edit("manifest.json", lambda d: d["skill_scoring"][0].update(sha256=digest))
        self.assertIn("missing/unknown private skill contexts", module.validate(self.root)[0])

    def test_audio_units_and_evidence(self):
        p = CoursePackage(self.root, allow_draft=True)
        units = [m for m in p.list_materials() if m["kind"] == "audio_unit"]
        self.assertEqual(len(units), 57)
        domains = {"listening":0,"phonology":0}
        modes = {"hear":0,"say":0,"hear_say":0}
        clips = set()
        for u in units:
            lesson = p.material(u["id"])
            domains[lesson["domain"]] += 1
            self.assertGreater(len(lesson["instructions"]), 200)
            self.assertNotIn("tasks", lesson)
            self.assertNotIn("segments", lesson)
            for task in p.list_tasks(u["id"]):
                modes[task["modality"]] += 1
                self.assertNotIn("criterion", task)
                self.assertNotIn("segments", task)
                self.assertNotIn("transcript", task)
                if task["clip_id"]:
                    clips.add(task["clip_id"])
                    self.assertEqual(task["availability"], "awaiting_reviewed_audio")
                    self.assertIn("audio_playback", task["requirements"])
                else:
                    self.assertEqual(task["availability"], "requires_speech_runtime")
                if task["modality"] in ("say", "hear_say"):
                    self.assertIn("speech_capture", task["requirements"])
                    self.assertIn("acoustic_or_human_review", task["requirements"])
        self.assertEqual(domains, {"listening":29,"phonology":28})
        self.assertEqual(modes, {"hear":77,"say":29,"hear_say":8})
        self.assertEqual(len(clips), 85)

    def test_audio_teaching_prompt_repairs(self):
        p = CoursePackage(self.root, allow_draft=True)
        endings = p.list_tasks("material.en.a1.phonology.01.o03.audio")[0]
        for word in ("cats", "dogs", "buses", "worked", "played", "wanted"):
            self.assertNotIn(word, endings["prompt"].lower())
        self.assertEqual(endings["modality"], "hear")
        repair = p.list_tasks("material.en.b1.phonology.02.o02.audio")
        self.assertIn("13 или 30", repair[0]["prompt"])
        self.assertIn("Выбери любое", repair[1]["prompt"])
        self.assertTrue(all(t["modality"] == "hear_say" for t in repair))

    def test_audio_script_missing(self):
        e = module.load(self.root, "manifest.json")["audio_scoring"][0]
        self.edit(e["path"], lambda d: d["scripts"].pop())
        digest = hashlib.sha256((self.root / e["path"]).read_bytes()).hexdigest()
        self.edit("manifest.json", lambda d: d["audio_scoring"][0].update(sha256=digest))
        self.assertIn("missing/unknown audio scripts", module.validate(self.root)[0])

    def test_audio_transcript_leak(self):
        e = next(m for m in module.load(self.root, "manifest.json")["materials"] if m["kind"] == "audio_unit")
        self.edit(e["path"], lambda d: d["tasks"][0].update(transcript="secret"))
        digest = hashlib.sha256((self.root / e["path"]).read_bytes()).hexdigest()
        self.edit("manifest.json", lambda d: next(m for m in d["materials"] if m["id"] == e["id"]).update(sha256=digest))
        self.assertTrue(any("invalid audio public task fields" in x for x in module.validate(self.root)[0]))

    def test_audio_cannot_claim_ready(self):
        e = next(m for m in module.load(self.root, "manifest.json")["materials"] if m["kind"] == "audio_unit")
        self.edit(e["path"], lambda d: d["tasks"][0].update(availability="text_ready"))
        digest = hashlib.sha256((self.root / e["path"]).read_bytes()).hexdigest()
        self.edit("manifest.json", lambda d: next(m for m in d["materials"] if m["id"] == e["id"]).update(sha256=digest))
        self.assertTrue(any("audio draft cannot claim ready assets" in x for x in module.validate(self.root)[0]))

    def test_assessment_public_leak(self):
        e = module.load(self.root, "manifest.json")["assessments"][0]
        self.edit(e["path"], lambda d: d["tasks"][0].update(criterion="leak"))
        digest = hashlib.sha256((self.root / e["path"]).read_bytes()).hexdigest()
        self.edit("manifest.json", lambda d: d["assessments"][0].update(sha256=digest))
        self.assertTrue(any("invalid assessment public task fields" in x for x in module.validate(self.root)[0]))

    def test_assessment_missing_key(self):
        e = module.load(self.root, "manifest.json")["assessment_scoring"][0]
        self.edit(e["path"], lambda d: d["keys"].pop())
        digest = hashlib.sha256((self.root / e["path"]).read_bytes()).hexdigest()
        self.edit("manifest.json", lambda d: d["assessment_scoring"][0].update(sha256=digest))
        self.assertIn("missing/unknown assessment forms or keys", module.validate(self.root)[0])

    def test_assessment_audio_cannot_be_text(self):
        e = module.load(self.root, "manifest.json")["assessments"][0]
        def edit(d):
            t = next(t for t in d["tasks"] if t["domain"] == "listening")
            t.update(modality="text", requirements=["written_response"], clip_id=None, availability="draft_text")
        self.edit(e["path"], edit)
        digest = hashlib.sha256((self.root / e["path"]).read_bytes()).hexdigest()
        self.edit("manifest.json", lambda d: d["assessments"][0].update(sha256=digest))
        self.assertTrue(any("invalid assessment domain modality" in x for x in module.validate(self.root)[0]))

    def test_path_escape(self):
        with self.assertRaises(ValueError):
            module.read(self.root, "../manifest.json")

if __name__ == "__main__":
    unittest.main()

    def test_lexical_progression_rejects_missing_group_even_with_valid_hash(self):
        entry=module.load(self.root,"manifest.json")["lexical_progression"]
        self.edit(entry["path"],lambda d:d["groups"].pop())
        digest=hashlib.sha256((self.root/entry["path"]).read_bytes()).hexdigest()
        self.edit("manifest.json",lambda d:d["lexical_progression"].update(sha256=digest))
        self.assertTrue(any("Unclassified repeated lexical forms" in e for e in module.validate(self.root)[0]))
