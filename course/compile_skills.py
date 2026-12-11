"""Reproduce public skill cases and private scoring files from authored records."""
import argparse
import hashlib
import json
from pathlib import Path

if __package__:
    from .skill_schema import DOMAINS, MODALITIES, CONTEXT, DIMENSIONS
else:
    from skill_schema import DOMAINS, MODALITIES, CONTEXT, DIMENSIONS

ROOT = Path(__file__).resolve().parent
LEVELS = ("a0","a1","a2","b1","b2","c1")
LIMITS = "Два связанных задания одного учебного кейса; это практика, не независимая аттестация. Дополнительные жанры, альтернативные контексты, отложенные проверки, экспертная рецензия и калибровка остаются открытыми."

TRANSFER_LIMITS = "Два связанных задания и перенос на новый контекст; это практика, не независимая аттестация. Экспертная рецензия, эквивалентность сложности и калибровка остаются открытыми."

def dump(data):
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"

def build(root=ROOT, check=False):
    root = Path(root).resolve()
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    if manifest["status"] != "draft":
        raise ValueError("Authoring compiler only supports draft packages")
    outcomes = json.loads((root / "outcomes.json").read_text(encoding="utf-8"))["outcomes"]
    expected = {o["id"]: o for o in outcomes if o["domain"] in DOMAINS}
    index = {x["id"]: x for x in manifest["materials"] if x["kind"] == "skill_case"}
    score_index = {x["level"]: x for x in manifest["skill_scoring"]}
    seen, changes = set(), []
    def emit(entry, data):
        path = (root / entry["path"]).resolve()
        if not path.is_relative_to(root):
            raise ValueError("Path outside package")
        raw = dump(data).encode("utf-8")
        digest = hashlib.sha256(raw).hexdigest()
        if entry["sha256"] != digest or not path.is_file() or path.read_bytes() != raw:
            changes.append((path, raw, entry, digest))
    for level in LEVELS:
        keys, contexts, task_contexts = [], [], []
        for suffix in ("reading_writing", "interaction"):
            source_path = f"authoring/skills/{level}_{suffix}.json"
            source = json.loads((root / source_path).read_text(encoding="utf-8"))
            if source["schema_version"] != 1 or source["status"] != "draft":
                raise ValueError("Unsupported skill authoring source")
            for r in source["records"]:
                oid = r["outcome_id"]
                target = expected.get(oid)
                if target is None or oid in seen or target["level"] != level.upper() or target["level"] != r["level"] or target["domain"] != r["domain"] or target["statement"] != r["title"]:
                    raise ValueError(f"Unknown, duplicate or wrong-scope skill outcome: {oid}")
                seen.add(oid)
                iid = f"material.{oid}.case"
                entry = index[iid]
                if entry["review_status"] != "draft" or entry["revision"] != 1 or entry["objective_ids"] != [oid]:
                    raise ValueError("Do not overwrite reviewed, revised or mislinked skill cases")
                kind = r.get("context_kind", "none")
                tasks = []
                for i, t in enumerate(r["tasks"], 1):
                    modality = t.get("modality", "text")
                    tid = f"task.{oid}.case.{i}"
                    keys.append({"task_id":tid,"material_id":iid,"revision":1,"outcome_id":oid,"criterion":t["criterion"],"rubric_dimensions":DIMENSIONS[r["domain"]],"status":"draft"})
                    transfer="stimulus" in t
                    if transfer and (i!=3 or kind=="audio_script" or (modality,kind) not in (("text","none"),("speech","interlocutor_policy"))):
                        raise ValueError("Invalid skill transfer source")
                    if "private_context" in t:
                        if not transfer or modality!="speech" or kind!="interlocutor_policy":
                            raise ValueError("Unexpected task-local private context")
                        task_contexts.append({"task_id":tid,"material_id":iid,"revision":1,"kind":"interlocutor_policy","content":t["private_context"],"status":"draft"})
                    elif transfer and modality=="speech":
                        raise ValueError("Speech transfer requires its own role")
                    task={"id":tid,"sequence":i,"modality":modality,"prompt":t["prompt"],"assistance":"none" if transfer else "allowed_recorded","evidence_candidate":MODALITIES[modality],"availability":CONTEXT[kind]}
                    if transfer:
                        task["stimulus"]=t["stimulus"]
                    tasks.append(task)
                if kind != "none":
                    contexts.append({"material_id":iid,"revision":1,"kind":kind,"content":r["private_context"],"status":"draft"})
                payload = {"schema_version":1,"id":iid,"revision":1,"kind":"skill_case","level":r["level"],"language":"en","instruction_language":"ru","objective_ids":[oid],"prerequisites":[],"title":r["title"],"instructions":r["strategy"],"domain":r["domain"],"stimulus":r["stimulus"],"context_kind":kind,"tasks":tasks,"provenance":{"type":"original_draft","source":source_path},"review_status":"draft","limits":TRANSFER_LIMITS if len(tasks)==3 else LIMITS}
                emit(entry, payload)
        score={"schema_version":1,"level":level.upper(),"keys":keys,"contexts":contexts}
        if task_contexts:
            score["task_contexts"]=task_contexts
        emit(score_index[level.upper()], score)
    if seen != set(expected) or set(index) != {f"material.{oid}.case" for oid in seen}:
        raise ValueError("Skill authoring coverage mismatch")
    if changes and check:
        raise ValueError("Generated skill artifacts differ: " + ", ".join(str(x[0].relative_to(root)) for x in changes))
    if changes:
        for path, raw, entry, digest in changes:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
            entry["sha256"] = digest
        (root / "manifest.json").write_text(dump(manifest), encoding="utf-8")
    print(f"Skill compiler: {len(seen)} outcomes, {len(changes)} changed files")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    build(args.root, args.check)
