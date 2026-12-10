import hashlib
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from checkpoints import CheckpointPackage
from reader import CoursePackage
from validate import validate,load

class CheckpointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p=CheckpointPackage(ROOT,allow_draft=True)
    def test_explicit_opt_in(self):
        with self.assertRaisesRegex(ValueError,"opt-in"):
            CheckpointPackage(ROOT)
    def test_all_remaining_outcomes_and_public_boundary(self):
        tasks=self.p.tasks()
        self.assertEqual(len(tasks),263)
        outcomes=CoursePackage(ROOT,allow_draft=True).outcomes()
        self.assertEqual({t["outcome_id"] for t in tasks},{o["id"] for o in outcomes if not o["assessments"]})
        self.assertEqual(len({t["id"] for t in tasks}),263)
        self.assertEqual(len(self.p.tasks(domain="grammar")),122)
        self.assertEqual(sum(bool(t["clip_id"]) for t in tasks),31)
        for t in tasks:
            self.assertEqual(t["assistance"],"none")
            self.assertFalse({"criterion","segments","role","dimensions"} & set(t))
            if t["clip_id"]:
                self.assertEqual(t["availability"],"awaiting_reviewed_audio")
        coverage=CoursePackage(ROOT,allow_draft=True).coverage()["levels"]
        for key,count in (("outcomes_with_assessment",108),("outcomes_with_checkpoint",263),("outcomes_with_any_draft_independent_item",371)):
            self.assertEqual(sum(d[key] for l in coverage.values() for d in l["domains"].values()),count)
    def test_separate_examiner_and_scorer(self):
        task=next(t for t in self.p.tasks() if t["modality"]=="dialogue")
        self.assertTrue(self.p.examiner_context(task["id"])["role"])
        self.assertNotIn("criterion",self.p.examiner_context(task["id"]))
        self.assertTrue(self.p.scorer_reference(task["id"])["criterion"])
        self.assertNotIn("role",self.p.scorer_reference(task["id"]))
    def test_instruction_requires_actual_action(self):
        t=self.p.for_outcome("en.a0.listening.02.o03")
        self.assertIn("action_response",t["requirements"])
        self.assertNotIn("written_response",t["requirements"])
    def test_hash_pinned_and_invalid_private_leak_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"course"
            shutil.copytree(ROOT,root,ignore=shutil.ignore_patterns("__pycache__"))
            m=load(root,"manifest.json")
            e=m["checkpoint_banks"][0]
            p=root/e["path"]
            data=json.loads(p.read_text(encoding="utf-8"))
            data["tasks"][0]["criterion"]="not public"
            p.write_text(json.dumps(data),encoding="utf-8")
            self.assertTrue(any("checkpoint hash mismatch" in x for x in validate(root)[0]))
            e["sha256"]=hashlib.sha256(p.read_bytes()).hexdigest()
            (root/"manifest.json").write_text(json.dumps(m),encoding="utf-8")
            self.assertTrue(any("invalid checkpoint public task fields" in x for x in validate(root)[0]))
