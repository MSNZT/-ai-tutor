"""Copy-only draft.43 -> draft.44 additive vocabulary migration.

Existing public tasks, scoring keys and lexical senses must be byte-equivalent
as parsed JSON, with unchanged order within their original sequence. All
non-lexical evidence files and other manifest declarations must remain identical.
No old progress is assigned to new vocabulary. Stop all writers first.
"""
import argparse
import json
from pathlib import Path
if __package__:
    from .migration_42_43 import copy_migration,evidence_files,sha
    from .validate import validate
else:
    from migration_42_43 import copy_migration,evidence_files,sha
    from validate import validate

FROM_VERSION="2.0.0-draft.43"
TO_VERSION="2.0.0-draft.44"
CHANGED_OUTCOMES={"en.a1.lexis.01.o01","en.a1.lexis.01.o02","en.a1.lexis.01.o03","en.a1.lexis.02.o02"}

def load(root,path):
    return json.loads((root/path).read_bytes())

def subset(old,new,id_key):
    """No mutation/removal/reordering of an existing evidence record."""
    old_ids=[x[id_key] for x in old]
    old_set=set(old_ids)
    new_ids=[x[id_key] for x in new]
    if len(set(new_ids))!=len(new_ids) or len(old_set)!=len(old_ids):
        raise ValueError("Duplicate evidence identity")
    if [x for x in new if x[id_key] in old_set]!=old:
        raise ValueError("Existing lexical evidence changed or reordered")
    return [x for x in new if x[id_key] not in old_set]

def same_except(old,new,fields):
    if {k:v for k,v in old.items() if k not in fields}!={k:v for k,v in new.items() if k not in fields}:
        raise ValueError("Non-additive metadata change")

def additive_compatibility(old_root,new_root,*,from_version,to_version,changed_outcomes):
    """Explicit version pair and authored outcome allowlist; never infer equivalence."""
    changed_levels={oid.split(".")[1].upper() for oid in changed_outcomes}
    old_root,new_root=Path(old_root).resolve(),Path(new_root).resolve()
    old,new=load(old_root,"manifest.json"),load(new_root,"manifest.json")
    if old.get("version")!=from_version or new.get("version")!=to_version:
        raise ValueError("Only "+from_version+" -> "+to_version+" supported")
    for root in (old_root,new_root):
        errors,_=validate(root)
        if errors:
            raise ValueError("Invalid course: "+"; ".join(errors))
    same_except(old,new,{"version","materials","lexical_scoring","lexical_review_banks"})
    old_files,new_files=evidence_files(old_root),evidence_files(new_root)
    if old_files!=new_files:
        raise ValueError("Evidence file set changed")
    allowed=set()
    new_senses=set()
    new_tasks=set()
    if [x["id"] for x in old["materials"]]!=[x["id"] for x in new["materials"]]:
        raise ValueError("Material identity/order changed")
    for a,b in zip(old["materials"],new["materials"]):
        if a==b:
            continue
        same_except(a,b,{"sha256"})
        oid=".".join(a["id"].split(".")[1:-1])
        if oid not in changed_outcomes or a["kind"]!="lexical_unit":
            raise ValueError("Unexpected changed material")
        path=a["path"]
        before,after=load(old_root,path),load(new_root,path)
        same_except(before,after,{"senses","tasks"})
        # The sense records are append-only and the old transfer task retains
        # its position relative to all earlier tasks.
        if after["senses"][:len(before["senses"])]!=before["senses"]:
            raise ValueError("Existing lexical senses changed")
        added=subset(before["senses"],after["senses"],"id")
        ids={s["id"] for s in added}
        tasks=subset(before["tasks"],after["tasks"],"id")
        if not ids or any(t["sense_id"] not in ids for t in tasks):
            raise ValueError("Unexpected new lexical task")
        new_senses.update(ids)
        new_tasks.update(t["id"] for t in tasks)
        allowed.add(path)
    if not new_senses:
        raise ValueError("Expected additive vocabulary")
    if [x["level"] for x in old["lexical_scoring"]]!=[x["level"] for x in new["lexical_scoring"]]:
        raise ValueError("Scorer level order changed")
    scorer_new=set()
    for a,b in zip(old["lexical_scoring"],new["lexical_scoring"]):
        if a==b:
            continue
        same_except(a,b,{"sha256"})
        if a["level"] not in changed_levels:
            raise ValueError("Unexpected changed scorer")
        path=a["path"]
        before,after=load(old_root,path),load(new_root,path)
        same_except(before,after,{"keys"})
        for k in subset(before["keys"],after["keys"],"task_id"):
            if k["sense_id"] not in new_senses:
                raise ValueError("New scorer for old sense")
            scorer_new.add(k["task_id"])
        allowed.add(path)
    if scorer_new!=new_tasks:
        raise ValueError("New scorer identities do not match new tasks")
    if [x["level"] for x in old["lexical_review_banks"]]!=[x["level"] for x in new["lexical_review_banks"]]:
        raise ValueError("Review level order changed")
    reviewed=set()
    for a,b in zip(old["lexical_review_banks"],new["lexical_review_banks"]):
        if a==b:
            continue
        same_except(a,b,{"sha256","scoring_sha256"})
        if a["level"] not in changed_levels:
            raise ValueError("Unexpected changed review bank")
        for path,field,key in ((a["path"],"tasks","id"),(a["scoring_path"],"keys","task_id")):
            before,after=load(old_root,path),load(new_root,path)
            same_except(before,after,{field})
            entries=subset(before[field],after[field],key)
            if {r["sense_id"] for r in entries}!={sid for sid in new_senses if sid.split(".")[2].upper()==a["level"]}:
                raise ValueError("New review entries differ from added senses")
            if field=="tasks":
                reviewed.update(r["sense_id"] for r in entries)
            allowed.add(path)
    if reviewed!=new_senses:
        raise ValueError("Missing new review contexts")
    if any(sha(old_root/p)!=sha(new_root/p) for p in old_files-allowed):
        raise ValueError("Other evidence files changed")
    return {"from_version":from_version,"to_version":to_version,
            "from_manifest_sha256":sha(old_root/"manifest.json"),
            "to_manifest_sha256":sha(new_root/"manifest.json"),
            "new_senses":len(new_senses),"new_initial_tasks":len(new_tasks),
            "unchanged_evidence_files":len(old_files-allowed)}

def additive_supplement_compatibility(old_root,new_root,*,versions,manifest_pair,
                                     changed_outcomes,level,supplement_sha,batch_id,pack_count):
    """Verify one explicit version pair with only an appended lexical library."""
    old_root,new_root=Path(old_root),Path(new_root)
    if (sha(old_root/"manifest.json"),sha(new_root/"manifest.json"))!=manifest_pair:
        raise ValueError(f"Unsupported {level} lexical expansion pair")
    report=additive_compatibility(old_root,new_root,from_version=versions[0],
                                  to_version=versions[1],changed_outcomes=changed_outcomes)
    old_lessons,new_lessons=(root/"authoring/lessons" for root in (old_root,new_root))
    level_name=level.lower()
    supplement=level_name+"_lexical_supplement.json"
    old_files={path.name for path in old_lessons.glob("*.json")}
    if old_files!={path.name for path in new_lessons.glob("*.json")} or any(
            sha(old_lessons/name)!=sha(new_lessons/name) for name in old_files-{supplement}):
        raise ValueError("Unexpected guided authoring changes")
    if sha(new_lessons/supplement)!=supplement_sha:
        raise ValueError(f"Unrecognized {level} lexical pack sidecar")
    before,after=(load(folder,supplement) for folder in (old_lessons,new_lessons))
    same_except(before,after,{"packs"})
    added=subset(before["packs"],after["packs"],"id")
    prefix=f"{level_name}.extra.batch_{batch_id}_"
    if len(added)!=pack_count or any(not pack["id"].startswith(prefix) for pack in added):
        raise ValueError(f"Unexpected {level} lexical packs")
    return report


def compatibility(old_root,new_root):
    return additive_compatibility(old_root,new_root,from_version=FROM_VERSION,to_version=TO_VERSION,changed_outcomes=CHANGED_OUTCOMES)

def migrate(source,destination,old_root,new_root):
    return copy_migration(source,destination,old_root,new_root,compatibility(old_root,new_root))

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source",type=Path,required=True)
    parser.add_argument("--destination",type=Path,required=True)
    parser.add_argument("--old-root",type=Path,required=True)
    parser.add_argument("--new-root",type=Path,default=Path(__file__).resolve().parent)
    args=parser.parse_args()
    print(json.dumps(migrate(args.source,args.destination,args.old_root,args.new_root),indent=2))
    return 0
if __name__=="__main__":
    raise SystemExit(main())
