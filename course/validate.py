"""Standalone structural validator; no app imports or network. Not pedagogical certification."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

LEVELS = ("A0", "A1", "A2", "B1", "B2", "C1")
DOMAINS = ("grammar", "lexis", "listening", "reading", "speaking", "writing", "phonology", "pragmatics", "integration")
GATES = ("coverage", "content_review", "independent_assessment", "retention", "listening_audio", "speaking_audio", "pronunciation", "grading_calibration", "offline_portability", "migration", "learner_pilot")

def read(root, rel):
    if not isinstance(rel, str) or not rel or Path(rel).is_absolute():
        raise ValueError("invalid relative path")
    path = (root / rel).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError(f"missing/outside package: {rel}")
    return path

def load(root, rel):
    return json.loads(read(root, rel).read_text(encoding="utf-8"))

def validate(root, release=False):
    root = Path(root)
    errors = []
    m = load(root, "manifest.json")
    s = load(root, m["standard"])
    if m["schema_version"] != 1 or s["schema_version"] != 1:
        errors.append("unsupported schema")
    if s["language"] != "en" or tuple(s["levels"]) != LEVELS or set(s["domains"]) != set(DOMAINS):
        errors.append("invalid scope")
    if m["status"] not in ("draft", "beta", "released"):
        errors.append("invalid manifest status")
    release = release or m["status"] == "released"
    objectives = {}
    seen = set()
    for o in s["objectives"]:
        oid = o["id"]
        if oid in objectives or not oid.startswith(f'en.{o["level"].lower()}.{o["domain"]}.'):
            errors.append(f"invalid/duplicate objective: {oid}")
        objectives[oid] = o
        seen.add((o["level"], o["domain"]))
        if not o["statement"].strip() or not o["source_basis"] or not set(o["source_basis"]) <= set(s["sources"]):
            errors.append(f"missing statement/source: {oid}")
        if o["status"] not in ("specified", "authored", "reviewed", "validated"):
            errors.append(f"invalid objective status: {oid}")
        if release and (o["status"] != "validated" or not o["materials"] or not o["assessments"]):
            errors.append(f"unvalidated/uncovered objective: {oid}")
    if seen != {(l, d) for l in LEVELS for d in DOMAINS}:
        errors.append("missing/unknown level-domain coverage")
    indexes = {}
    for kind in ("materials", "assessments", "assets"):
        index = {}
        for item in m[kind]:
            iid = item["id"]
            if iid in index:
                errors.append(f"duplicate {kind} ID: {iid}")
            index[iid] = item
            try:
                p = read(root, item["path"])
                if hashlib.sha256(p.read_bytes()).hexdigest() != item["sha256"]:
                    errors.append(f"hash mismatch: {iid}")
            except (OSError, ValueError) as e:
                errors.append(f"{iid}: {e}")
            if kind != "assets":
                if not item["objective_ids"] or not set(item["objective_ids"]) <= set(objectives):
                    errors.append(f"invalid objective link: {iid}")
                if release and item.get("review_status") != "reviewed":
                    errors.append(f"unreviewed material/assessment: {iid}")
            elif release and not item.get("license"):
                errors.append(f"missing asset license: {iid}")
        indexes[kind] = index
    for oid, o in objectives.items():
        for kind in ("materials", "assessments"):
            for iid in o[kind]:
                if iid not in indexes[kind] or oid not in indexes[kind][iid]["objective_ids"]:
                    errors.append(f"broken {kind} reference: {oid}/{iid}")
    if set(m["release_gates"]) != set(LEVELS):
        errors.append("invalid release level set")
    for level in LEVELS:
        gate_set = m["release_gates"].get(level, {})
        if set(gate_set) != set(GATES):
            errors.append(f"invalid release gate set: {level}")
        for gate, record in gate_set.items():
            if record["status"] not in ("pending", "in_progress", "passed", "failed"):
                errors.append(f"invalid gate status: {level}/{gate}")
            if record["status"] == "passed":
                if not record["evidence"]:
                    errors.append(f"passed gate lacks evidence: {level}/{gate}")
                for rel in record["evidence"]:
                    try:
                        read(root, rel)
                    except (OSError, ValueError) as e:
                        errors.append(f"{level}/{gate}: {e}")
            if release and record["status"] != "passed":
                errors.append(f"release gate not passed: {level}/{gate}")
    if release and m["status"] != "released":
        errors.append("manifest not released")
    return errors, len(objectives)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--release", action="store_true")
    args = parser.parse_args()
    try:
        errors, count = validate(args.root, args.release)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        print(f"Invalid package: {e}", file=sys.stderr)
        return 1
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print(f"Structural validation passed: {count} requirement groups; not pedagogical certification.")
    return 0

if __name__ == "__main__":
    sys.exit(main())
