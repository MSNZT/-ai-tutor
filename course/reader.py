"""Read-only, offline course interface. Does not depend on ai_tutor or learner state."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import sys

if __package__:
    from .validate import load, read, validate, LEVELS, DOMAINS
    from .recognition import read_bank
    from .checkpoint_schema import read_checked
    from .lexical_progression import load_progression
else:
    from validate import load, read, validate, LEVELS, DOMAINS
    from recognition import read_bank
    from checkpoint_schema import read_checked
    from lexical_progression import load_progression

class CoursePackage:
    def __init__(self, root=None, *, allow_draft=False):
        self.root = Path(root or Path(__file__).resolve().parent).resolve()
        errors, _ = validate(self.root)
        if errors:
            raise ValueError("Invalid course package: " + "; ".join(errors))
        self._manifest = load(self.root, "manifest.json")
        if self._manifest["status"] != "released" and not allow_draft:
            raise ValueError("Unreleased course: explicit allow_draft required")
        self._groups = {o["id"]: o for o in load(self.root, self._manifest["standard"])["objectives"]}
        self._outcomes = {o["id"]: o for o in load(self.root, self._manifest["outcomes"])["outcomes"]}
        self._policy = {o["outcome_id"]: o for o in load(self.root, self._manifest["outcome_policy"])["entries"]}
        self._materials = {m["id"]: m for m in self._manifest["materials"]}

    def metadata(self):
        return {k: self._manifest[k] for k in ("course_id", "schema_version", "version", "status")}

    def outcomes(self, level=None, domain=None):
        if level is not None and level not in LEVELS:
            raise ValueError("Unknown level")
        if domain is not None and domain not in DOMAINS:
            raise ValueError("Unknown domain")
        return [deepcopy(o) for o in self._outcomes.values()
                if (level is None or level == o["level"]) and (domain is None or domain == o["domain"])]

    def outcome(self, oid):
        return {"outcome": deepcopy(self._outcomes[oid]), "policy": deepcopy(self._policy[oid])}

    def list_materials(self, level=None):
        if level is not None and level not in LEVELS:
            raise ValueError("Unknown level")
        return [deepcopy(m) for m in self._materials.values() if level is None or any(
            (self._groups.get(oid) or self._outcomes[oid])["level"] == level for oid in m["objective_ids"])]

    def material(self, iid):
        # Only the supported explanation schema is currently exposed. Do not
        # return future task/scoring payloads without a separate allowlist.
        entry = self._materials[iid]
        if entry["kind"] not in ("explanation", "grammar_unit", "lexical_unit", "skill_case", "audio_unit"):
            raise ValueError("Unsupported learner material kind")
        import hashlib
        raw = read(self.root, entry["path"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
            raise ValueError("Material changed since validation")
        payload = json.loads(raw)
        allowed = ("id", "revision", "kind", "level", "language", "instruction_language",
                   "title", "instructions", "steps", "review_status", "limits")
        if entry["kind"] == "lexical_unit":
            allowed = tuple(k for k in allowed if k != "steps") + ("senses",)
            if "alphabet_reference" in payload:
                allowed += ("alphabet_reference", "alphabet_note")
        if entry["kind"] == "skill_case":
            allowed = tuple(k for k in allowed if k != "steps") + ("domain", "stimulus", "context_kind")
        if entry["kind"] == "audio_unit":
            allowed = tuple(k for k in allowed if k != "steps") + ("domain",)
        return {k: deepcopy(payload[k]) for k in allowed}

    def list_tasks(self, iid):
        entry = self._materials[iid]
        if entry["kind"] not in ("grammar_unit", "lexical_unit", "skill_case", "audio_unit"):
            return []
        import hashlib
        raw = read(self.root, entry["path"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
            raise ValueError("Material changed since validation")
        if entry["kind"] == "lexical_unit":
            fields = ("id", "sense_id", "phase", "modality", "prompt", "assistance", "evidence_candidate")
            return [{k: deepcopy(t[k]) for k in fields} for t in json.loads(raw)["tasks"]]
        if entry["kind"] == "skill_case":
            fields = ("id", "sequence", "modality", "prompt", "assistance", "evidence_candidate", "availability")
            return [{k: deepcopy(t[k]) for k in fields+("stimulus",) if k in t} for t in json.loads(raw)["tasks"]]
        if entry["kind"] == "audio_unit":
            fields = ("id", "sequence", "modality", "prompt", "clip_id", "requirements", "assistance", "evidence_candidate", "availability")
            return [{k: deepcopy(t[k]) for k in fields} for t in json.loads(raw)["tasks"]]
        fields = ("id", "phase", "format", "modality", "prompt", "assistance", "evidence_candidate")
        result = [{k: deepcopy(t[k]) for k in fields} for t in json.loads(raw)["tasks"]]
        # A separate recognition item is weak receptive evidence, never production.
        for task in result:
            if task["format"] == "selection_text" and task["phase"] == "controlled":
                task["evidence_candidate"] = "recognition"
        recognition = read_bank(self.root, self._manifest["grammar_recognition"], read)
        public_fields = fields + ("options",)
        return [{k: deepcopy(t[k]) for k in public_fields} for t in recognition if t["material_id"] == iid] + result


    def lexical_progression(self):
        """Author-draft context links, not equivalence or mastered knowledge."""
        return load_progression(self.root,self._manifest,read)

    def lexical_inventory(self):
        units = [m for m in self.list_materials() if m["kind"] == "lexical_unit"]
        by_level = {level: {"units": 0, "sense_records": 0, "productive_targets": 0, "receptive_first": 0, "tasks": 0} for level in LEVELS}
        forms, nonnumeric = set(), set()
        for entry in units:
            lesson = self.material(entry["id"])
            row = by_level[lesson["level"]]
            row["units"] += 1
            row["sense_records"] += len(lesson["senses"])
            for sense in lesson["senses"]:
                row["productive_targets" if sense["learning_target"] == "productive_target" else "receptive_first"] += 1
                forms.add(sense["expression"].casefold())
                if sense["pos"] != "number":
                    nonnumeric.add(sense["expression"].casefold())
            row["tasks"] += len(self.list_tasks(entry["id"]))
        return {"levels": by_level, "distinct_forms":len(forms), "distinct_nonnumber_forms":len(nonnumeric),
                "repeated_forms":len(self.lexical_progression()["groups"]),
                "warning": "Records count senses and expressions, including repeated forms and numbers. Distinct forms are not unique lemmas or mastery."}

    def coverage(self):
        checkpoints = {t["outcome_id"] for e in self._manifest["checkpoint_banks"] for t in read_checked(self.root, e, read)["tasks"]}
        import hashlib
        delayed = set()
        delayed_all = set()
        for name in ("grammar_delayed","lexis_delayed","reading_delayed","writing_delayed","remaining_delayed"):
            entry=self._manifest[name]
            raw=read(self.root,entry["path"]).read_bytes()
            if hashlib.sha256(raw).hexdigest()!=entry["sha256"]:
                raise ValueError("Delayed bank changed since validation")
            tasks=json.loads(raw)["tasks"]
            delayed_all.update(t["outcome_id"] for t in tasks)
            delayed.update(t["outcome_id"] for t in tasks if t["modality"]=="text")
        result = {}
        for level in LEVELS:
            domains = {}
            for domain in DOMAINS:
                outcomes = self.outcomes(level, domain)
                groups = [g for g in self._groups.values() if g["level"] == level and g["domain"] == domain]
                domains[domain] = {
                    "groups": len(groups),
                    "groups_with_any_material": sum(bool(g["materials"]) for g in groups),
                    "outcomes": len(outcomes),
                    "outcomes_with_direct_material": sum(bool(o["materials"]) for o in outcomes),
                    "outcomes_with_assessment": sum(bool(o["assessments"]) for o in outcomes),
                    "outcomes_with_checkpoint": sum(o["id"] in checkpoints for o in outcomes),
                    "outcomes_with_any_draft_independent_item": sum(bool(o["assessments"]) or o["id"] in checkpoints for o in outcomes),
                    "outcomes_with_draft_delayed_text_item": sum(o["id"] in delayed for o in outcomes),
                    "outcomes_with_any_draft_delayed_item": sum(o["id"] in delayed_all for o in outcomes),
                    "validated_outcomes": sum(o["status"] == "validated" for o in outcomes),
                }
            gates = self._manifest["release_gates"][level]
            result[level] = {"domains": domains, "gates_passed": sum(g["status"] == "passed" for g in gates.values()),
                             "gates_total": len(gates)}
        return {"course": self.metadata(), "levels": result,
                "warning": "Coverage is inventory, not CEFR proficiency or verified learning effectiveness."}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path)
    parser.add_argument("--allow-draft", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("coverage")
    sub.add_parser("lexical-inventory")
    ls = sub.add_parser("materials")
    ls.add_argument("--level", choices=LEVELS)
    show = sub.add_parser("show")
    show.add_argument("id")
    tasks = sub.add_parser("tasks")
    tasks.add_argument("id")
    objectives = sub.add_parser("outcomes")
    objectives.add_argument("--level", choices=LEVELS)
    objectives.add_argument("--domain", choices=DOMAINS)
    args = parser.parse_args()
    try:
        package = CoursePackage(args.root, allow_draft=args.allow_draft)
        if args.command == "coverage":
            data = package.coverage()
        elif args.command == "lexical-inventory":
            data = package.lexical_inventory()
        elif args.command == "materials":
            data = package.list_materials(args.level)
        elif args.command == "show":
            data = package.material(args.id)
        elif args.command == "tasks":
            data = package.list_tasks(args.id)
        else:
            data = package.outcomes(args.level, args.domain)
        print(json.dumps(data, ensure_ascii=False, indent=2))
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(str(e), file=sys.stderr)
        return 1
    return 0

if __name__ == "__main__":
    sys.exit(main())
