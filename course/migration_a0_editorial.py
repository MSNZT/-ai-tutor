"""Explicit copy-only migration for the reviewed A0 editorial package.

Both packages are draft.45 but have different manifest hashes. This is NOT a
generic re-pin tool. Close all writers and keep the original database and
old course checkout. Changed-task historical evidence requires manual review.
"""
import argparse
import json
from pathlib import Path

if __package__:
    from .migration_42_43 import copy_migration,evidence_files,sha
    from .reader import CoursePackage
    from .learning import PracticeCourse
    from .lesson_planner import LessonPlan,route_registry
else:
    from migration_42_43 import copy_migration,evidence_files,sha
    from reader import CoursePackage
    from learning import PracticeCourse
    from lesson_planner import LessonPlan,route_registry

VERSION="2.0.0-draft.45"
APPROVED_PAIR=("357bd85889889cd7fab840a47185851a3174a45585dc72f860d45a8068953af6","110c1de665f53602c0df480d1d86d283e68d9d07d2d1665b4eb176cc6525bbd1")
PHASES=("a0.phase.01","a0.phase.02","a0.phase.03","a0.phase.04")


def _tasks(path):
    data=json.loads(path.read_bytes())
    tasks=data.get("tasks")
    if not isinstance(tasks,list):
        raise ValueError("Changed evidence file is not a public task bank")
    result={task["id"]:task for task in tasks}
    if len(result)!=len(tasks):
        raise ValueError("Duplicate public task ID")
    return result


def _changed_tasks(old_root,new_root):
    old_files,new_files=evidence_files(old_root),evidence_files(new_root)
    if old_files!=new_files:
        raise ValueError("Evidence inventory changed; manual migration required")
    changed=set()
    changed_files=0
    for name in sorted(old_files):
        before,after=old_root/name,new_root/name
        if sha(before)==sha(after):
            continue
        if not name.startswith(("content/","assessments/")):
            raise ValueError("Private scoring, outcome or other evidence changed")
        a,b=_tasks(before),_tasks(after)
        if a.keys()!=b.keys():
            raise ValueError("Public task inventory changed")
        changed.update(tid for tid in a if a[tid]!=b[tid])
        changed_files+=1
    return changed,changed_files


def _guided_compatibility(old,new):
    if old.targets.keys()!=new.targets.keys():
        raise ValueError("Practice target inventory changed")
    if route_registry(old).keys()!=route_registry(new).keys():
        raise ValueError("Guided phase inventory changed")
    old_skills,new_skills=old.guided_skills,new.guided_skills
    for name in ("skills","reviews"):
        previous,current=getattr(old_skills,name),getattr(new_skills,name)
        if any(current.get(key)!=value for key,value in previous.items()):
            raise ValueError("Existing guided "+name+" contract changed")
    count=0
    for phase in PHASES:
        a,b=LessonPlan(old,"A0",phase),LessonPlan(new,"A0",phase)
        if (a.route_id!=b.route_id or a.digest!=b.digest
                or a.compatibility_content_digest!=b.compatibility_content_digest
                or not a.steps.keys()<=b.steps.keys()):
            raise ValueError("Existing guided route contract changed")
        for sid in a.steps:
            if a.steps[sid]!=b.steps[sid] or a.step_digest(sid)!=b.step_digest(sid):
                raise ValueError("Existing guided step contract changed")
            count+=1
        for name in ("bindings","conversations"):
            previous=getattr(old_skills,name).get(a.route_id,{})
            current=getattr(new_skills,name).get(b.route_id,{})
            if any(current.get(key)!=value for key,value in previous.items()):
                raise ValueError("Existing guided "+name+" contract changed")
    return count


def _compatibility(old_root,new_root):
    old_root,new_root=Path(old_root).resolve(),Path(new_root).resolve()
    old_hash,new_hash=sha(old_root/"manifest.json"),sha(new_root/"manifest.json")
    if (old_hash,new_hash)!=APPROVED_PAIR:
        raise ValueError("Unsupported A0 editorial manifest pair")
    a,b=json.loads((old_root/"manifest.json").read_bytes()),json.loads((new_root/"manifest.json").read_bytes())
    if a["version"]!=VERSION or b["version"]!=VERSION or a["status"]!="draft" or b["status"]!="draft":
        raise ValueError("Only the reviewed draft.45 editorial pair is supported")
    # CoursePackage checks all referenced public/private material hashes.
    old=PracticeCourse(CoursePackage(old_root,allow_draft=True))
    new=PracticeCourse(CoursePackage(new_root,allow_draft=True))
    changed,n=_changed_tasks(old_root,new_root)
    count=_guided_compatibility(old,new)
    return {"from_version":VERSION,"to_version":VERSION,
            "from_manifest_sha256":old_hash,"to_manifest_sha256":new_hash,
            "changed_public_tasks":len(changed),"changed_public_files":n,
            "preserved_guided_steps":count},changed


def compatibility(old_root,new_root):
    return _compatibility(old_root,new_root)[0]


def _check_history(db,tables,changed):
    # No automatic credit for a revised task, even if its key or ID is stable.
    # This runs against the transactional snapshot, not an earlier live query.
    for table,column in (("practice_attempts","task"),("exposures","task"),
                         ("unified_form_items","task"),("guided_bank_reviews","task_id")):
        if table not in tables:
            continue
        if any(row[0] in changed for row in db.execute(f"SELECT DISTINCT {column} FROM {table}")):
            raise ValueError("Historical attempts on changed A0 tasks require manual evidence migration")
    for table in ("guided_bank_reviews","guided_adaptive_reviews"):
        if table in tables and db.execute(f"SELECT 1 FROM {table} WHERE completed_at IS NULL LIMIT 1").fetchone():
            raise ValueError("Finish or abandon active guided reviews before migration")


def migrate(source,destination,old_root,new_root):
    report,changed=_compatibility(old_root,new_root)
    return copy_migration(source,destination,old_root,new_root,report,
                          preflight=lambda db,tables:_check_history(db,tables,changed))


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
