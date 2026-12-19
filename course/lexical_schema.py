"""Portable lexical teaching payloads and private scoring references."""
import hashlib
import json
import re

SENSE_FIELDS = {"id", "expression", "meaning_ru", "pos", "example", "register", "region",
                "learning_target", "pronunciation_status", "provenance"}
TASK_FIELDS = {"id", "sense_id", "phase", "modality", "prompt", "assistance", "evidence_candidate"}
MODES = {"productive_target", "receptive_first"}
PHASES = {"recognition": "recognition", "production": "controlled_production", "transfer": "novel_transfer"}

def nonempty(x):
    return isinstance(x, str) and bool(x.strip())

def reveals_production_answer(prompt, reference):
    return bool(re.search(r"(?<![A-Za-z])"+re.escape(reference)+r"(?![A-Za-z])",
                          prompt,re.IGNORECASE))

def check_lexical(payload, objectives):
    errors = []
    oid = payload["objective_ids"][0]
    if len(payload["objective_ids"]) != 1 or oid not in objectives or objectives[oid].get("domain") != "lexis" or "group_id" not in objectives[oid]:
        errors.append("lexical unit must target one atomic lexical outcome")
    if "alphabet_reference" in payload:
        alphabet = payload["alphabet_reference"]
        if oid != "en.a0.lexis.02.o01" or not nonempty(payload.get("alphabet_note")) or [a["letter"] for a in alphabet] != list("ABCDEFGHIJKLMNOPQRSTUVWXYZ") or any(set(a) != {"letter", "name_ipa_us", "alternative_ipa"} or not nonempty(a["name_ipa_us"]) or not isinstance(a["alternative_ipa"], list) or not all(nonempty(x) for x in a["alternative_ipa"]) for a in alphabet):
            errors.append("invalid alphabet reference")
    senses = {}
    seen_meanings = set()
    for sense in payload["senses"]:
        if set(sense) != SENSE_FIELDS or not all(nonempty(v) for v in sense.values()):
            errors.append("invalid lexical sense fields")
            continue
        sid = sense["id"]
        identity = (sense["expression"].casefold(), sense["pos"], sense["meaning_ru"].casefold())
        if sid in senses or identity in seen_meanings or not sid.startswith("sense." + oid + "."):
            errors.append(f"duplicate/invalid lexical sense: {sid}")
        if sense["learning_target"] not in MODES or sense["pronunciation_status"] not in {"not_reviewed", "reviewed"}:
            errors.append(f"invalid lexical sense policy: {sid}")
        senses[sid] = sense
        seen_meanings.add(identity)
    if not senses:
        errors.append("empty lexical unit")
    task_ids, evidence, transfers = set(), set(), 0
    for task in payload["tasks"]:
        if set(task) != TASK_FIELDS:
            errors.append("invalid lexical public task fields (no scoring data allowed)")
            continue
        tid, phase, sid = task["id"], task["phase"], task["sense_id"]
        if tid in task_ids or not nonempty(task["prompt"]) or phase not in PHASES:
            errors.append(f"duplicate/invalid lexical task: {tid}")
        task_ids.add(tid)
        if task["modality"] != "text" or task["assistance"] != "none" or PHASES.get(phase) != task["evidence_candidate"]:
            errors.append(f"invalid lexical evidence policy: {tid}")
        if phase == "transfer":
            transfers += 1
            if sid is not None or tid != f"task.{oid}.lexical_transfer":
                errors.append(f"invalid lexical transfer: {tid}")
        else:
            if sid not in senses or tid != f"task.{sid}.{phase}" or (sid, phase) in evidence:
                errors.append(f"invalid lexical task-sense link: {tid}")
            evidence.add((sid, phase))
    expected = {(sid, "recognition") for sid in senses} | {
        (sid, "production") for sid, sense in senses.items() if sense["learning_target"] == "productive_target"}
    if transfers != 1 or evidence != expected:
        errors.append("missing/extra lexical practice phase")
    return errors

def check_lexical_keys(root, entries, read, tasks, levels):
    errors, keyed, seen_levels = [], set(), set()
    for entry in entries:
        level = entry["level"]
        if level in seen_levels or level not in levels:
            errors.append(f"duplicate/invalid lexical scoring level: {level}")
        seen_levels.add(level)
        raw = read(root, entry["path"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
            errors.append(f"lexical scoring hash mismatch: {level}")
        data = json.loads(raw)
        if data["schema_version"] != 1 or data["level"] != level:
            errors.append(f"invalid lexical scoring schema: {level}")
        for key in data["keys"]:
            tid = key["task_id"]
            if set(key) != {"task_id", "material_id", "revision", "outcome_id", "sense_id", "reference", "criterion"} or tid in keyed or tasks.get(tid) != (key["material_id"], key["revision"], key["outcome_id"], level, key["sense_id"]):
                errors.append(f"invalid/duplicate lexical scorer link: {tid}")
            if not nonempty(key["reference"]) or not nonempty(key["criterion"]):
                errors.append(f"missing lexical scorer reference: {tid}")
            keyed.add(tid)
    if keyed != set(tasks):
        errors.append("missing/unknown lexical scoring keys")
    return errors
