"""Reproduce the supplemental public banks and private scoring payloads."""
import argparse
import hashlib
import json
from pathlib import Path
if __package__:
    from .checkpoint_schema import MODES,DIMENSIONS
else:
    from checkpoint_schema import MODES,DIMENSIONS
ROOT=Path(__file__).resolve().parent
LEVELS=("a0","a1","a2","b1","b2","c1")
def dump(data):
    return json.dumps(data,ensure_ascii=False,indent=2)+"\n"

def build(root=ROOT,check=False):
    root=Path(root).resolve()
    m=json.loads((root/"manifest.json").read_text(encoding="utf-8"))
    if m["status"]!="draft":
        raise ValueError("Draft compiler only")
    targets={o["id"]:o for o in json.loads((root/"outcomes.json").read_text(encoding="utf-8"))["outcomes"] if not o["assessments"]}
    index={x["level"]:x for x in m["checkpoint_banks"]}
    seen,changes=set(),[]
    def emit(entry,payload,private=False):
        pathkey,hashkey=("scoring_path","scoring_sha256") if private else ("path","sha256")
        path=(root/entry[pathkey]).resolve()
        if not path.is_relative_to(root):
            raise ValueError("Path outside package")
        raw=dump(payload).encode("utf-8")
        sha=hashlib.sha256(raw).hexdigest()
        if entry[hashkey]!=sha or not path.is_file() or path.read_bytes()!=raw:
            changes.append((path,raw,entry,hashkey,sha))
    for l in LEVELS:
        level=l.upper()
        tasks,keys=[],[]
        for suffix in ("grammar","skills"):
            source=json.loads((root/f"authoring/checkpoints/{l}_{suffix}.json").read_text(encoding="utf-8"))
            if source["schema_version"]!=1 or source["level"]!=level or source["status"]!="draft":
                raise ValueError("Invalid checkpoint source")
            for r in source["records"]:
                oid=r["outcome_id"]
                target=targets.get(oid)
                if target is None or target["level"]!=level or target["domain"]!=r["domain"] or oid in seen:
                    raise ValueError(f"Invalid source outcome: {oid}")
                seen.add(oid)
                mode=r["modality"]
                if mode=="hear_say" and r["domain"]=="phonology":
                    mode="hear_say_write"
                tid=f"checkpoint.{oid}.v1"
                cid=f"clip.checkpoint.{oid}.v1" if r["segments"] else None
                tasks.append({"id":tid,"revision":1,"domain":r["domain"],"outcome_id":oid,"modality":mode,"stimulus":r["stimulus"],"prompt":r["prompt"],"requirements":MODES[mode],"clip_id":cid,"assistance":"none","availability":"awaiting_reviewed_audio" if cid else "draft_text" if mode=="text" else "requires_speech_runtime"})
                keys.append({"task_id":tid,"revision":1,"outcome_id":oid,"criterion":r["criterion"],"dimensions":DIMENSIONS[r["domain"]],"segments":r["segments"],"role":r["role"],"status":"draft"})
        entry=index[level]
        emit(entry,{"schema_version":1,"level":level,"status":"draft","tasks":tasks})
        emit(entry,{"schema_version":1,"level":level,"status":"draft","keys":keys},True)
    if seen!=set(targets):
        raise ValueError("Checkpoint coverage mismatch")
    if changes and check:
        raise ValueError("Generated checkpoint files differ: "+", ".join(str(x[0].relative_to(root)) for x in changes))
    if changes:
        for path,raw,entry,hashkey,sha in changes:
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(raw)
            entry[hashkey]=sha
        (root/"manifest.json").write_text(dump(m),encoding="utf-8")
    print(f"Checkpoint compiler: {len(seen)} outcomes, {len(changes)} changed files")
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,default=ROOT)
    p.add_argument("--check",action="store_true")
    args=p.parse_args()
    build(args.root,args.check)
