import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("course_validator", ROOT / "validate.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

class TestCourseValidator(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for name in ("manifest.json", "standard.json", "outcomes.json", "legacy_inventory.json", "legacy_crosswalk.json", "outcome_policy.json"):
            shutil.copy(ROOT / name, self.root / name)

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

    def test_path_escape(self):
        with self.assertRaises(ValueError):
            module.read(self.root, "../manifest.json")

if __name__ == "__main__":
    unittest.main()
