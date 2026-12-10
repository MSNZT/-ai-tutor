"""Recognition bank is separate from production and from scorer-only keys."""
import hashlib
import json

def read_bank(root, entry, read, public=True):
    kind = "public" if public else "key"
    path = read(root, entry[kind + "_path"])
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != entry[kind + "_sha256"]:
        raise ValueError(f"recognition {kind} hash mismatch")
    data = json.loads(raw)
    if data["schema_version"] != 1:
        raise ValueError("unsupported recognition schema")
    return data["tasks" if public else "keys"]

def check_recognition(root, entry, read, objectives, materials, other_tasks):
    errors = []
    public = read_bank(root, entry, read)
    keys = read_bank(root, entry, read, False)
    expected = {o["id"] for o in objectives.values() if o.get("domain") == "grammar" and "group_id" in o}
    seen, tasks = set(), {}
    fields = {"id", "outcome_id", "material_id", "revision", "phase", "modality", "format", "prompt", "options", "assistance", "evidence_candidate"}
    for task in public:
        if set(task) != fields:
            errors.append("invalid recognition public fields")
            continue
        oid, tid = task["outcome_id"], task["id"]
        material = materials.get(task["material_id"], {})
        if oid not in expected or oid in seen or tid in tasks or tid in other_tasks or tid != f"task.{oid}.recognition":
            errors.append(f"invalid recognition target: {tid}")
        seen.add(oid)
        tasks[tid] = task
        if material.get("kind") != "grammar_unit" or material.get("objective_ids") != [oid] or material.get("revision") != task["revision"]:
            errors.append(f"recognition material mismatch: {tid}")
        if (task["phase"], task["modality"], task["format"], task["assistance"], task["evidence_candidate"]) != ("recognition", "text", "choice", "none", "recognition"):
            errors.append(f"invalid recognition policy: {tid}")
        options = task["options"]
        if not isinstance(task["prompt"], str) or not task["prompt"].strip() or not isinstance(options, list) or len(options) != 2 or not all(isinstance(x, str) and x.strip() for x in options) or options[0] == options[1]:
            errors.append(f"invalid recognition options: {tid}")
    if seen != expected:
        errors.append("missing/unknown recognition outcomes")
    keyed = set()
    for key in keys:
        tid = key["task_id"]
        if set(key) != {"task_id", "outcome_id", "correct_index"} or tid in keyed or tid not in tasks or key["outcome_id"] != tasks[tid]["outcome_id"] or type(key["correct_index"]) is not int or key["correct_index"] not in (0, 1):
            errors.append(f"invalid recognition key: {tid}")
        keyed.add(tid)
    if keyed != set(tasks):
        errors.append("missing/unknown recognition keys")
    return errors
