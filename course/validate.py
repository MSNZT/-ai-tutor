"""Standalone structural validator; no app imports or network. Not pedagogical certification."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

if __package__:
    from .material_schema import check_material
    from .recognition import check_recognition
    from .lexical_schema import check_lexical_keys
    from .lexical_progression import load_progression
    from .skill_schema import check_skill_keys
    from .audio_schema import check_audio_keys
    from .assessment_schema import check_assessments
    from .checkpoint_schema import check_checkpoints
    from .grammar_diagnostic_schema import load_delayed
    from .remaining_diagnostic_schema import load_remaining
    from .lexical_review import load_review_banks
    from .trajectory import dependency_chronology,load_trajectory
    from .release_evidence import subject_hash,check_evidence
    from .bridge_acceptance import inventory as bridge_pilot_inventory
else:
    from material_schema import check_material
    from recognition import check_recognition
    from lexical_schema import check_lexical_keys
    from lexical_progression import load_progression
    from skill_schema import check_skill_keys
    from audio_schema import check_audio_keys
    from assessment_schema import check_assessments
    from checkpoint_schema import check_checkpoints
    from grammar_diagnostic_schema import load_delayed
    from remaining_diagnostic_schema import load_remaining
    from lexical_review import load_review_banks
    from trajectory import dependency_chronology,load_trajectory
    from release_evidence import subject_hash,check_evidence
    from bridge_acceptance import inventory as bridge_pilot_inventory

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
        # A requirement group is an aggregate, not a second assessment
        # target. Its atom-level coverage is checked below. Requiring a
        # separate direct form on each group contradicts the atom-level banks.
        if release and o["status"] != "validated":
            errors.append(f"unvalidated objective group: {oid}")
    if seen != {(l, d) for l in LEVELS for d in DOMAINS}:
        errors.append("missing/unknown level-domain coverage")
    atomic = load(root, m["outcomes"])
    if atomic["schema_version"] != 1 or atomic["standard_version"] != s["standard_version"]:
        errors.append("invalid atomic outcome version")
    groups = dict(objectives)
    covered_groups = set()
    for o in atomic["outcomes"]:
        oid = o["id"]
        gid = o["group_id"]
        parent = groups.get(gid)
        if oid in objectives or not oid.startswith(gid + ".o") or parent is None:
            errors.append(f"invalid/duplicate atomic outcome: {oid}")
        elif (o["level"], o["domain"]) != (parent["level"], parent["domain"]):
            errors.append(f"atomic outcome scope mismatch: {oid}")
        if not o["statement"].strip() or not o["modalities"] or not o["source_basis"] or not set(o["source_basis"]) <= set(s["sources"]):
            errors.append(f"missing atomic outcome fields: {oid}")
        if o["status"] not in ("specified", "authored", "reviewed", "validated"):
            errors.append(f"invalid atomic status: {oid}")
        if release and (o["status"] != "validated" or o["descriptor_mapping_status"] != "reviewed"
                        or not o["materials"]):
            errors.append(f"unvalidated/uncovered atomic outcome: {oid}")
        covered_groups.add(gid)
        objectives[oid] = o
    if covered_groups != set(groups):
        errors.append("missing/unknown atomic outcome groups")
    if "legacy_crosswalk" in m:
        legacy = load(root, "legacy_inventory.json")
        crosswalk = load(root, m["legacy_crosswalk"])
        legacy_ids = {b["id"] for b in legacy["blocks"]}
        mapped_ids = set()
        candidates = set()
        if crosswalk["baseline_commit"] != legacy["baseline_commit"]:
            errors.append("legacy crosswalk baseline mismatch")
        for link in crosswalk["links"]:
            lid = link["legacy_id"]
            if lid in mapped_ids or not link["group_candidates"] or not set(link["group_candidates"]) <= set(groups):
                errors.append(f"invalid legacy crosswalk: {lid}")
            mapped_ids.add(lid)
            candidates.update(link["group_candidates"])
        if mapped_ids != legacy_ids:
            errors.append("missing/unknown legacy crosswalk IDs")
        if {g["id"] for g in crosswalk["groups_without_direct_candidate"]} != set(groups) - candidates:
            errors.append("inconsistent legacy gap inventory")
    policy = load(root, m["outcome_policy"])
    if policy["schema_version"] != 1:
        errors.append("invalid outcome policy version")
    atomic_ids = set(objectives) - set(groups)
    policy_ids = set()
    for entry in policy["entries"]:
        oid = entry["outcome_id"]
        if oid in policy_ids or oid not in atomic_ids:
            errors.append(f"invalid policy outcome: {oid}")
        policy_ids.add(oid)
        if not entry["conditions"].strip() or not entry["cefr_scale_candidates"] or not entry["required_evidence"]:
            errors.append(f"incomplete outcome policy: {oid}")
        if not set(entry["recommended_prior_groups"]) <= set(groups):
            errors.append(f"unknown recommended group: {oid}")
        prior = entry["recommended_prior_outcomes"] + entry["hard_prerequisites"]
        if not set(prior) <= atomic_ids or oid in prior:
            errors.append(f"invalid prerequisite: {oid}")
        if release and (entry["review_status"] != "reviewed" or entry["descriptor_status"] != "reviewed"):
            errors.append(f"outcome policy not reviewed: {oid}")
    if policy_ids != atomic_ids:
        errors.append("missing/unknown outcome policy IDs")
    graph = {e["outcome_id"]: e["hard_prerequisites"] for e in policy["entries"]}
    active, visited = set(), set()
    def visit(oid):
        if oid in active:
            raise ValueError(f"hard prerequisite cycle at {oid}")
        if oid not in visited:
            active.add(oid)
            for parent in graph.get(oid, []):
                visit(parent)
            active.remove(oid)
            visited.add(oid)
    for oid in graph:
        visit(oid)
    indexes = {}
    grammar_tasks = {}
    lexical_tasks = {}
    skill_tasks = {}
    audio_tasks = {}
    audio_clips = {}
    skill_contexts = {}
    skill_transfer_contexts = {}
    lexical_senses = set()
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
                if kind == "materials":
                    payload = json.loads(p.read_text(encoding="utf-8"))
                    errors.extend(check_material(payload, item, objectives))
                    if item["kind"] == "grammar_unit":
                        for task in payload["tasks"]:
                            tid = task["id"]
                            if tid in grammar_tasks:
                                errors.append(f"duplicate global task ID: {tid}")
                            grammar_tasks[tid] = (item["id"], item["revision"], item["objective_ids"][0], payload["level"])
                    if item["kind"] == "lexical_unit":
                        for sense in payload["senses"]:
                            if sense["id"] in lexical_senses:
                                errors.append(f"duplicate global lexical sense ID: {sense['id']}")
                            lexical_senses.add(sense["id"])
                        for task in payload["tasks"]:
                            tid = task["id"]
                            if tid in lexical_tasks or tid in grammar_tasks:
                                errors.append(f"duplicate global task ID: {tid}")
                            lexical_tasks[tid] = (item["id"], item["revision"], item["objective_ids"][0], payload["level"], task["sense_id"])
                    if item["kind"] == "skill_case":
                        for task in payload["tasks"]:
                            tid = task["id"]
                            if tid in skill_tasks:
                                errors.append(f"duplicate skill task ID: {tid}")
                            skill_tasks[tid] = (item["id"],item["revision"],item["objective_ids"][0],payload["level"],payload["domain"])
                            if task.get("sequence")==3 and task["modality"]=="speech":
                                skill_transfer_contexts[tid]=(item["id"],item["revision"],"interlocutor_policy",payload["level"])
                        if payload["context_kind"] != "none":
                            skill_contexts[item["id"]] = (item["revision"],payload["context_kind"],payload["level"])
                    if item["kind"] == "audio_unit":
                        for task in payload["tasks"]:
                            tid = task["id"]
                            if tid in audio_tasks:
                                errors.append(f"duplicate audio task ID: {tid}")
                            audio_tasks[tid] = (item["id"],item["revision"],item["objective_ids"][0],payload["level"])
                            cid = task["clip_id"]
                            if cid is not None:
                                if cid in audio_clips:
                                    errors.append(f"duplicate audio clip ID: {cid}")
                                audio_clips[cid] = (tid,payload["level"])
            except (OSError, ValueError, TypeError, KeyError, IndexError) as e:
                errors.append(f"{iid}: {e}")
            if kind != "assets":
                if not item["objective_ids"] or not set(item["objective_ids"]) <= set(objectives):
                    errors.append(f"invalid objective link: {iid}")
                for oid in item["objective_ids"]:
                    if oid in objectives and iid not in objectives[oid][kind]:
                        errors.append(f"missing reverse {kind} link: {oid}/{iid}")
                if release and item.get("review_status") != "reviewed":
                    errors.append(f"unreviewed material/assessment: {iid}")
            elif release and not item.get("license"):
                errors.append(f"missing asset license: {iid}")
        indexes[kind] = index
    keyed = set()
    key_levels = set()
    for entry in m.get("scoring_keys", []):
        level = entry["level"]
        if level in key_levels or level not in LEVELS:
            errors.append(f"duplicate/invalid scoring level: {level}")
        key_levels.add(level)
        path = read(root, entry["path"])
        if hashlib.sha256(path.read_bytes()).hexdigest() != entry["sha256"]:
            errors.append(f"scoring key hash mismatch: {level}")
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["schema_version"] != 1 or data["level"] != level:
            errors.append(f"invalid scoring key file: {level}")
        for key in data["keys"]:
            tid = key["task_id"]
            if tid in keyed or grammar_tasks.get(tid) != (key["material_id"], key["revision"], key["outcome_id"], level):
                errors.append(f"invalid/duplicate scorer link: {tid}")
            keyed.add(tid)
            if key["scoring_mode"] != "rubric_reference" or not key["criterion"].strip() or not key["reference_answers"] or not all(isinstance(a, str) and a.strip() for a in key["reference_answers"]):
                errors.append(f"invalid scoring reference: {tid}")
    if keyed != set(grammar_tasks):
        errors.append("missing/unknown grammar scoring keys")
    errors.extend(check_recognition(root, m["grammar_recognition"], read, objectives, indexes["materials"], grammar_tasks))
    if set(lexical_tasks) & set(grammar_tasks):
        errors.append("duplicate grammar/lexical task ID")
    errors.extend(check_lexical_keys(root, m.get("lexical_scoring", []), read, lexical_tasks, LEVELS))
    try:
        load_progression(root,m,read)
    except (OSError,ValueError,TypeError,KeyError,IndexError,AttributeError) as e:
        errors.append(f"invalid lexical progression: {e}")
    if set(skill_tasks) & (set(grammar_tasks) | set(lexical_tasks)):
        errors.append("duplicate cross-domain skill task ID")
    errors.extend(check_skill_keys(root, m.get("skill_scoring", []), read, skill_tasks, skill_contexts, LEVELS, skill_transfer_contexts))
    if set(audio_tasks) & (set(grammar_tasks) | set(lexical_tasks) | set(skill_tasks)):
        errors.append("duplicate cross-domain audio task ID")
    errors.extend(check_audio_keys(root, m.get("audio_scoring", []), read, audio_tasks, audio_clips, LEVELS))
    try:
        errors.extend(check_assessments(root, m, objectives, read, LEVELS))
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError) as e:
        errors.append(f"invalid assessment package: {e}")
    try:
        errors.extend(check_checkpoints(root, m, objectives, read, LEVELS))
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError) as e:
        errors.append(f"invalid checkpoint package: {e}")
    for domain in ("grammar","lexis","reading","writing"):
        try:
            load_delayed(root,m,objectives,read,LEVELS,domain=domain)
        except (OSError,ValueError,TypeError,KeyError,IndexError,AttributeError) as e:
            errors.append(f"invalid {domain} delayed bank: {e}")
    try:
        load_remaining(root,m,objectives,read)
    except (OSError,ValueError,TypeError,KeyError,IndexError,AttributeError) as e:
        errors.append(f"invalid remaining delayed bank: {e}")
    try:
        load_review_banks(root,m,read)
    except (OSError,ValueError,TypeError,KeyError,IndexError,AttributeError) as e:
        errors.append(f"invalid lexical review bank: {e}")
    for oid, o in objectives.items():
        for kind in ("materials", "assessments"):
            for iid in o[kind]:
                if iid not in indexes[kind] or oid not in indexes[kind][iid]["objective_ids"]:
                    errors.append(f"broken {kind} reference: {oid}/{iid}")
    try:
        trajectory=load_trajectory(root,m,atomic["outcomes"],read)
        chronology=dependency_chronology(root,trajectory,{e["outcome_id"]:e for e in policy["entries"]},read)
        if chronology["hard_order_violations"]:
            errors.append("hard prerequisite appears after its learner outcome")
        if release and chronology["unreviewed_reverse_recommendations"]:
            errors.append("unreviewed reverse curriculum recommendations")
        if release:
            # Atoms without sampled form items MUST have their own
            # checkpoint; check_checkpoints above validates the exact
            # complement. A released teaching package must also have
            # routes for every phase, not just an exercise catalogue.
            registry=load(root,"authoring/lessons/index.json")
            expected={(level,p["id"]) for level,ps in trajectory.items() for p in ps}
            registered=[(r["level"],r["phase"]) for r in registry["routes"]]
            if set(registered)!=expected or len(registered)!=len(expected):
                errors.append("release requires guided routes for all trajectory phases")
            for r in registry["routes"]:
                names=[r[k] for k in ("path","extension","supplement") if k in r]
                names.extend(r.get("addenda",[]))
                names.extend(r.get("late_addenda",[]))
                for name in names:
                    if not isinstance(name,str) or Path(name).name!=name:
                        raise ValueError("invalid guided route path")
                    read(root,"authoring/lessons/"+name)
    except (OSError,ValueError,TypeError,KeyError,AttributeError) as e:
        errors.append(f"invalid trajectory: {e}")
    try:
        bridge_pilot_inventory(root)
    except (OSError,ValueError,TypeError,KeyError,AttributeError) as e:
        errors.append(f"invalid A0 bridge pilot: {e}")
    if set(m["release_gates"]) != set(LEVELS):
        errors.append("invalid release level set")
    review_subject=None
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
                        if review_subject is None:
                            review_subject=subject_hash(root,m,read)
                        check_evidence(root,m,level,gate,rel,read,subject=review_subject)
                    except (OSError, ValueError, TypeError, KeyError) as e:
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
    print(f"Structural validation passed: {count} requirement groups and atomic outcomes; not pedagogical certification.")
    return 0

if __name__ == "__main__":
    sys.exit(main())
