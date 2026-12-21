import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from guided_reduction_policy import load_policy, validate_policy


def binding(skill="example.skill", **kwargs):
    return SimpleNamespace(**{
        "mode": "spoken_production", "evidence": "application",
        "context": (), "variants": {"answer": (skill,)}, **kwargs
    })


def plan(route, steps, previous=None):
    return SimpleNamespace(route_id=route, previous=previous, reply_corrections={},
        steps={sid: (None, {"id": sid, "kind": kind}) for sid, kind in steps})


class ReductionPolicyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / "authoring" / "lessons" / "reduction_policy.json"
        self.path.parent.mkdir(parents=True)
        self.first = plan("example.first", [("one", "respond"), ("two", "recall")])
        self.second = plan("example.second", [("warmup", "respond"), ("future", "recall")], self.first)
        self.bindings = {self.first.route_id: {sid: binding() for sid in self.first.steps},
                         self.second.route_id: {sid: binding() for sid in self.second.steps}}
        self.row = {"target": ["example.second", "warmup"],
                    "sources": [["example.first", "one"], ["example.first", "two"]],
                    "required": [["example.first", "two"]]}

    def write(self, rows):
        self.path.write_text(json.dumps({"schema_version": 1, "rules": rows}))

    def test_optional_policy_and_new_route_names(self):
        self.assertEqual(load_policy(self.root), {})
        self.write([self.row])
        rules = load_policy(self.root)
        self.assertEqual(len(rules), 1)
        self.assertEqual(validate_policy(rules, [self.first, self.second], self.bindings), rules)

    def test_duplicate_self_or_insufficient_sources(self):
        for sources in ([self.row["sources"][0]] * 2,
                        [self.row["sources"][0]],
                        [self.row["target"], self.row["sources"][1]]):
            with self.subTest(sources=sources):
                self.write([{**self.row, "sources": sources, "required": []}])
                with self.assertRaises(ValueError):
                    load_policy(self.root)
        self.write([self.row, self.row])
        with self.assertRaises(ValueError):
            load_policy(self.root)

    def test_required_source_must_belong_to_rule(self):
        self.write([{**self.row, "required": [["other", "step"]]}])
        with self.assertRaises(ValueError):
            load_policy(self.root)

    def test_future_and_unrelated_route_rejected(self):
        unrelated = plan("unrelated", [("one", "recall")])
        for source in (["example.second", "future"], ["unrelated", "one"]):
            self.write([{**self.row, "sources": [source, self.row["sources"][1]]}])
            with self.assertRaises(ValueError):
                validate_policy(load_policy(self.root), [self.first, self.second, unrelated],
                                {**self.bindings, "unrelated": {"one": binding()}})

    def test_new_models_dialogues_and_context_are_never_reduced(self):
        self.write([self.row])
        rules = load_policy(self.root)
        for kind in ("model", "conversation", "listen_choice", "write"):
            self.second.steps["warmup"][1]["kind"] = kind
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                validate_policy(rules, [self.first, self.second], self.bindings)
        self.second.steps["warmup"][1]["kind"] = "respond"
        self.second.steps["warmup"][1]["composition"] = {"rule": "action"}
        with self.assertRaises(ValueError):
            validate_policy(rules, [self.first, self.second], self.bindings)
        del self.second.steps["warmup"][1]["composition"]
        self.bindings[self.second.route_id]["warmup"] = binding(context=("new.context",))
        with self.assertRaises(ValueError):
            validate_policy(rules, [self.first, self.second], self.bindings)

    def test_different_skills_or_assessment_mode_rejected(self):
        self.write([self.row])
        rules = load_policy(self.root)
        for candidate in (binding("other.skill"), binding(mode="written_production"),
                          binding(evidence="exposure"), binding(context=("other.context",))):
            self.bindings[self.first.route_id]["one"] = candidate
            with self.subTest(candidate=candidate), self.assertRaises(ValueError):
                validate_policy(rules, [self.first, self.second], self.bindings)

    def test_reply_and_unknown_target_rejected(self):
        self.write([self.row])
        rules = load_policy(self.root)
        self.second.steps["warmup"][1]["reply"] = "A real dialogue reply"
        with self.assertRaises(ValueError):
            validate_policy(rules, [self.first, self.second], self.bindings)
        self.write([{**self.row, "target": ["missing", "step"]}])
        with self.assertRaises(ValueError):
            validate_policy(load_policy(self.root), [self.first, self.second], self.bindings)


if __name__ == "__main__":
    unittest.main()
