"""Explicit, non-destructive migration for the navigation-only draft.42 -> .43.

Only a unified CourseSession database is supported. Preserve the old database;
do not infer equivalence for changed material, scorer, rubric or audio content.
Close the application and all writers before invoking.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from datetime import datetime,timezone

if __package__:
    from .validate import validate
else:
    from validate import validate

FROM_VERSION="2.0.0-draft.42"
TO_VERSION="2.0.0-draft.43"
DATA_DIRS=("content","scoring","assessments")
TOP_DATA=("standard.json","outcomes.json","outcome_policy.json","legacy_inventory.json","legacy_crosswalk.json")
REQUIRED_TABLES={"meta","taught","practice_attempts","exposures","modality_observations",
                 "diagnostic_playbacks","unified_forms","unified_form_items",
                 "practice_playbacks","practice_modality_observations"}

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def evidence_files(root):
    paths=set(TOP_DATA)
    for folder in DATA_DIRS:
        paths.update(str(p.relative_to(root)) for p in (root/folder).rglob("*") if p.is_file())
    return paths

def compatibility(old_root,new_root):
    old_root,new_root=Path(old_root).resolve(),Path(new_root).resolve()
    old=json.loads((old_root/"manifest.json").read_bytes())
    new=json.loads((new_root/"manifest.json").read_bytes())
    if old.get("version")!=FROM_VERSION or new.get("version")!=TO_VERSION:
        raise ValueError("Only draft.42 -> draft.43 supported")
    if "trajectory" in old or "trajectory" not in new:
        raise ValueError("Expected navigation-only revision")
    if {k:v for k,v in old.items() if k!="version"}!={k:v for k,v in new.items() if k not in ("version","trajectory")}:
        raise ValueError("Manifest content changed; manual evidence migration required")
    errors,_=validate(new_root)
    if errors:
        raise ValueError("Invalid destination course: "+"; ".join(errors))
    old_files,new_files=evidence_files(old_root),evidence_files(new_root)
    if old_files!=new_files or any(sha(old_root/p)!=sha(new_root/p) for p in sorted(old_files)):
        raise ValueError("Course evidence files changed")
    return {"from_version":FROM_VERSION,"to_version":TO_VERSION,
            "from_manifest_sha256":sha(old_root/"manifest.json"),
            "to_manifest_sha256":sha(new_root/"manifest.json"),
            "identical_evidence_files":len(old_files)}

def migrate(source,destination,old_root,new_root):
    """Snapshot and validate into a new file; never mutate source or overwrite."""
    old_root,new_root=Path(old_root).resolve(),Path(new_root).resolve()
    source,destination=Path(source).resolve(),Path(destination).resolve()
    if not source.is_file() or source==destination or destination.exists():
        raise ValueError("Existing source and unused destination required")
    if any(p.is_relative_to(r) for p in (source,destination) for r in (old_root,new_root)):
        raise ValueError("Learner DBs must be outside course roots")
    return copy_migration(source,destination,old_root,new_root,compatibility(old_root,new_root))

def copy_migration(source,destination,old_root,new_root,report,*,preflight=None):
    """Internal snapshot publication shared by explicit revision policies."""
    source,destination=Path(source).resolve(),Path(destination).resolve()
    old_root,new_root=Path(old_root).resolve(),Path(new_root).resolve()
    if not source.is_file() or source==destination or destination.exists():
        raise ValueError("Existing source and unused destination required")
    if any(p.is_relative_to(r) for p in (source,destination) for r in (old_root,new_root)):
        raise ValueError("Learner DBs must be outside course roots")
    from_version,to_version=report["from_version"],report["to_version"]
    if sha(old_root/"manifest.json")!=report["from_manifest_sha256"] or sha(new_root/"manifest.json")!=report["to_manifest_sha256"]:
        raise ValueError("Course manifest changed during migration")
    destination.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix=".migration-",suffix=".sqlite",dir=destination.parent)
    os.close(fd)
    try:
        # sqlite backup obtains a consistent snapshot; the original is opened
        # read-only, including WAL state. Caller must stop concurrent writers.
        src=sqlite3.connect(source.as_uri()+"?mode=ro",uri=True,timeout=10)
        dst=sqlite3.connect(tmp,timeout=10,isolation_level=None)
        try:
            src.backup(dst)
            dst.execute("PRAGMA journal_mode=DELETE")
            dst.execute("BEGIN IMMEDIATE")
            tables={r[0] for r in dst.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not REQUIRED_TABLES<=tables or tables & {"attempts","artifacts"}:
                raise ValueError("Expected unified CourseSession DB; separate legacy stores require manual migration")
            meta=dict(dst.execute("SELECT key,value FROM meta"))
            if any(meta.get(k)!=v for k,v in {"version":from_version,"manifest_sha256":report["from_manifest_sha256"],"schema_version":"1"}.items()):
                raise ValueError("Source learner DB not pinned to supplied old package")
            if any(dst.execute(sql).fetchone() for sql in (
                "SELECT 1 FROM practice_attempts WHERE completed_at IS NULL LIMIT 1",
                "SELECT 1 FROM exposures WHERE completed_at IS NULL LIMIT 1",
                "SELECT 1 FROM unified_forms WHERE status='active' LIMIT 1",
                "SELECT 1 FROM practice_playbacks WHERE completed_at IS NULL LIMIT 1",
                "SELECT 1 FROM diagnostic_playbacks WHERE completed_at IS NULL LIMIT 1")):
                raise ValueError("Finish or abandon active attempts before migration")
            if dst.execute("PRAGMA integrity_check").fetchone()[0]!="ok" or dst.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("Invalid source database integrity")
            if preflight is not None:
                preflight(dst,tables)
            counts={t:dst.execute("SELECT COUNT(*) FROM "+t).fetchone()[0] for t in sorted(REQUIRED_TABLES-{"meta"})}
            dst.execute("UPDATE meta SET value=? WHERE key='version'",(to_version,))
            dst.execute("UPDATE meta SET value=? WHERE key='manifest_sha256'",(report["to_manifest_sha256"],))
            dst.execute("CREATE TABLE IF NOT EXISTS course_migrations(from_version TEXT NOT NULL,to_version TEXT NOT NULL,from_manifest_sha256 TEXT NOT NULL,to_manifest_sha256 TEXT NOT NULL,migrated_at TEXT NOT NULL)")
            dst.execute("INSERT INTO course_migrations VALUES (?,?,?,?,?)",(from_version,to_version,report["from_manifest_sha256"],report["to_manifest_sha256"],datetime.now(timezone.utc).isoformat()))
            dst.execute("COMMIT")
            report["preserved_rows"]=counts
        finally:
            dst.close()
            src.close()
        # Atomic no-overwrite publication within the destination filesystem.
        os.link(tmp,destination)
        return report
    finally:
        for suffix in ("","-journal","-wal","-shm"):
            Path(tmp+suffix).unlink(missing_ok=True)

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
