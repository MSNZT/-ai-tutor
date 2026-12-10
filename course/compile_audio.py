"""Reproduce the draft audio units and scorer-only recording scripts."""
import argparse
import hashlib
import json
from pathlib import Path
if __package__:
    from .audio_schema import DOMAINS, MODES
else:
    from audio_schema import DOMAINS, MODES

ROOT = Path(__file__).resolve().parent
LEVELS = ("a0","a1","a2","b1","b2","c1")
LIMITS = "Сценарии и задания черновые. Аудио не записано и не проверено; текст не заменяет акустическое свидетельство. Две учебные задачи не являются независимой аттестацией."

def dump(data):
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"

def build(root=ROOT, check=False):
    root = Path(root).resolve()
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    if manifest["status"] != "draft":
        raise ValueError("Authoring compiler only supports draft packages")
    outcomes = json.loads((root / "outcomes.json").read_text(encoding="utf-8"))["outcomes"]
    expected = {o["id"]: o for o in outcomes if o["domain"] in DOMAINS}
    index = {x["id"]: x for x in manifest["materials"] if x["kind"] == "audio_unit"}
    score_index = {x["level"]: x for x in manifest["audio_scoring"]}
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
        source_path = f"authoring/audio/{level}.json"
        source = json.loads((root / source_path).read_text(encoding="utf-8"))
        if source["schema_version"] != 1 or source["status"] != "draft":
            raise ValueError("Unsupported audio source")
        keys, scripts = [], []
        for r in source["records"]:
            oid = r["outcome_id"]
            target = expected.get(oid)
            if target is None or oid in seen or target["level"] != level.upper() or target["level"] != r["level"] or target["domain"] != r["domain"] or target["statement"] != r["title"]:
                raise ValueError(f"Unknown, duplicate or wrong-scope audio outcome: {oid}")
            seen.add(oid)
            iid = f"material.{oid}.audio"
            entry = index[iid]
            if entry["review_status"] != "draft" or entry["revision"] != 1 or entry["objective_ids"] != [oid]:
                raise ValueError("Do not overwrite reviewed, revised or mislinked audio units")
            tasks = []
            for i, t in enumerate(r["tasks"], 1):
                mode = t["modality"]
                tid = f"task.{oid}.audio.{i}"
                evidence, requirements = MODES[mode]
                if (mode == "say") != (not t["segments"]):
                    raise ValueError("Inconsistent audio source segments")
                cid = f"clip.{oid}.{i}" if t["segments"] else None
                keys.append({"task_id":tid,"material_id":iid,"revision":1,"outcome_id":oid,"criterion":t["criterion"],"status":"draft"})
                if cid:
                    scripts.append({"clip_id":cid,"task_id":tid,"segments":t["segments"],"status":"script_only"})
                tasks.append({"id":tid,"sequence":i,"modality":mode,"prompt":t["prompt"],"clip_id":cid,"requirements":requirements,"assistance":"allowed_recorded","evidence_candidate":evidence,"availability":"awaiting_reviewed_audio" if cid else "requires_speech_runtime"})
            payload = {"schema_version":1,"id":iid,"revision":1,"kind":"audio_unit","level":r["level"],"language":"en","instruction_language":"ru","objective_ids":[oid],"prerequisites":[],"title":r["title"],"instructions":r["strategy"],"domain":r["domain"],"tasks":tasks,"provenance":{"type":"original_draft","source":source_path},"review_status":"draft","limits":LIMITS}
            emit(entry, payload)
        emit(score_index[level.upper()], {"schema_version":1,"level":level.upper(),"keys":keys,"scripts":scripts})
    if seen != set(expected) or set(index) != {f"material.{oid}.audio" for oid in seen}:
        raise ValueError("Audio authoring coverage mismatch")
    if changes and check:
        raise ValueError("Generated audio artifacts differ: " + ", ".join(str(x[0].relative_to(root)) for x in changes))
    if changes:
        for path, raw, entry, digest in changes:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
            entry["sha256"] = digest
        (root / "manifest.json").write_text(dump(manifest), encoding="utf-8")
    print(f"Audio compiler: {len(seen)} outcomes, {len(changes)} changed files")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    build(args.root, args.check)
