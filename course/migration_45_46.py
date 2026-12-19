"""Copy a pinned learner database after correcting exposed lexical answers."""
import argparse
import json
from pathlib import Path

if __package__:
    from .guided_contextual_recall import binding_hash
    from .learning import PracticeCourse, SUPERSEDED_PRACTICE_SCHEMA, SUPERSEDED_RECALL_SCHEMA
    from .migration_42_43 import copy_migration, evidence_files, sha
    from .reader import CoursePackage
else:
    from guided_contextual_recall import binding_hash
    from learning import PracticeCourse, SUPERSEDED_PRACTICE_SCHEMA, SUPERSEDED_RECALL_SCHEMA
    from migration_42_43 import copy_migration, evidence_files, sha
    from reader import CoursePackage

FROM_VERSION="2.0.0-draft.45"
TO_VERSION="2.0.0-draft.46"
APPROVED_PAIR=("2241992d26800012db402cd1a5b4cda670166a1b3ed9fa18d74682e96f87c6f4",
               "46db749f02c53cfed550201f26a5555841d3257fe1682488788584892fd51d9d")


def _compatibility(old_root,new_root):
    pair=(sha(old_root/"manifest.json"),sha(new_root/"manifest.json"))
    if pair!=APPROVED_PAIR:
        raise ValueError("Unsupported lexical prompt revision pair")
    old=PracticeCourse(CoursePackage(old_root,allow_draft=True))
    new=PracticeCourse(CoursePackage(new_root,allow_draft=True))
    if (old.version,new.version)!=(FROM_VERSION,TO_VERSION):
        raise ValueError("Unsupported lexical prompt version pair")
    files=evidence_files(old_root)
    if files!=evidence_files(new_root):
        raise ValueError("Evidence inventory changed")
    changed=set()
    for path in sorted(files):
        if sha(old_root/path)==sha(new_root/path):
            continue
        if not path.startswith("content/") or "/lexis/" not in path and not path.startswith("content/lexical_review_"):
            raise ValueError("Unexpected change outside public lexical materials")
        before=json.loads((old_root/path).read_bytes())
        after=json.loads((new_root/path).read_bytes())
        old_tasks,new_tasks=before.pop("tasks"),after.pop("tasks")
        if before!=after or len(old_tasks)!=len(new_tasks):
            raise ValueError("Lexical material or task inventory changed")
        for a,b in zip(old_tasks,new_tasks,strict=True):
            if a==b:
                continue
            if a["phase"]!="production" or {**a,"prompt":b["prompt"]}!=b:
                raise ValueError("Only lexical production prompts can change")
            changed.add(a["id"])
    def lessons(root):
        folder=root/"authoring/lessons"
        return {p.relative_to(folder):sha(p) for p in folder.rglob("*.json")}
    if lessons(old_root)!=lessons(new_root):
        raise ValueError("Guided lesson sources changed")
    old_review={task["id"]:task for task in old.review_tasks.values()}
    keys={key["task_id"]:key for key in old.review_keys}
    retired={tid:binding_hash(old_review[tid],keys[tid]) for tid in changed & old_review.keys()}
    if not retired or changed!={*retired,*(tid.removesuffix(".review.1")+".production" for tid in retired)}:
        raise ValueError("Expected paired lexical production and delayed prompt changes")
    report={"from_version":FROM_VERSION,"to_version":TO_VERSION,
            "from_manifest_sha256":pair[0],"to_manifest_sha256":pair[1],
            "revised_prompts":len(changed)}
    return report,changed,retired


def migrate(source,destination,old_root,new_root):
    old_root,new_root=Path(old_root),Path(new_root)
    report,changed,retired=_compatibility(old_root,new_root)

    def preserve_historical_attempts(db,tables):
        db.execute(SUPERSEDED_PRACTICE_SCHEMA)
        db.execute(SUPERSEDED_RECALL_SCHEMA)
        if "guided_contextual_recall" in tables:
            for tid,digest,completed in db.execute(
                    "SELECT task_id,binding_hash,completed_at FROM guided_contextual_recall"):
                if tid in retired and (completed is None or digest!=retired[tid]):
                    raise ValueError("Finish or abandon affected recalls and verify their original bindings")
        db.executemany("""INSERT INTO superseded_lexical_attempts
                          SELECT id FROM practice_attempts WHERE task=?""",((tid,) for tid in sorted(changed)))
        db.executemany("INSERT INTO superseded_lexical_recall VALUES (?,?)",sorted(retired.items()))
        report["superseded_practice_attempts"]=db.execute(
            "SELECT count(*) FROM superseded_lexical_attempts").fetchone()[0]

    return copy_migration(source,destination,old_root,new_root,report,preflight=preserve_historical_attempts)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source",type=Path,required=True)
    parser.add_argument("--destination",type=Path,required=True)
    parser.add_argument("--old-root",type=Path,required=True)
    parser.add_argument("--new-root",type=Path,default=Path(__file__).resolve().parent)
    args=parser.parse_args()
    print(json.dumps(migrate(args.source,args.destination,args.old_root,args.new_root),indent=2))


if __name__=="__main__":
    main()
