"""Copy a closed synthetic acceptance run; never touch a real learner profile."""
import json
import re
import shutil
import sqlite3
import subprocess
from pathlib import Path
from decimal import Decimal
from voice_beta_journal import run_directory,read_rows,sync_json

def locate_resume_archive(archive,output_root):
    """Match exact archived manifest/actions against an intact local run."""
    import hashlib
    import zipfile
    def digest(stream):
        h=hashlib.sha256()
        for block in iter(lambda:stream.read(1024*1024),b""):
            h.update(block)
        return h.hexdigest()
    with zipfile.ZipFile(archive) as z:
        with z.open("manifest.json") as f:manifest_hash=digest(f)
        with z.open("actions.jsonl") as f:actions_hash=digest(f)
    matches=[]
    for directory in sorted(Path(output_root).iterdir()):
        try:
            root=run_directory(directory)
            if not (root/"learner.sqlite").is_file():continue
            with (root/"manifest.json").open("rb") as f:
                if digest(f)!=manifest_hash:continue
            with (root/"actions.jsonl").open("rb") as f:
                if digest(f)==actions_hash:matches.append(root)
        except (OSError,ValueError):
            continue
    if len(matches)!=1:
        raise ValueError("Expected exactly one intact local synthetic run matching archive; use --resume-from with its original REPORT directory")
    return matches[0]

def plan_resume(source,root,manifest,steps,report):
    source=run_directory(source)
    old=json.loads((source/"manifest.json").read_text(encoding="utf-8"))
    if source.is_relative_to(Path(root).resolve()):
        raise ValueError("Synthetic resume directory must be outside the repository")
    if old.get("prepare_only") or not old.get("require_full_route") or old.get("mode")!="pcm":
        raise ValueError("Expected a prior full PCM acceptance run")
    if report["route_coverage"]["route_accounted"]:
        raise ValueError("Source route already completed")
    if not report.get("budget_accounting_complete",False):
        raise ValueError("Cannot establish remaining cloud budget: missing terminal usage or reserve")
    actions=read_rows(source/"actions.jsonl")
    if not actions or actions[-1].get("kind")!="run_end":
        raise ValueError("Resume requires an explicitly closed previous run")
    starts=[r for r in actions if r.get("kind")=="session_start"]
    ends=[r for r in actions if r.get("kind")=="session_end"]
    if not starts or not ends or starts[-1]["session"]!=ends[-1]["session"] or ends[-1].get("exit_code")!=0:
        raise ValueError("Previous lesson worker did not exit cleanly")
    # Require exact authored inventory, same voice installation and unchanged
    # course data. Code changes are permitted; persisted route digests remain
    # subject to the normal planner checks.
    for field in ("voice_commit","mode","scenario","seed","asr_policy","tts_backend","vox_voice","voice_en","voice_ru","pause_every"):
        if old.get(field)!=manifest.get(field):
            raise ValueError("Resume configuration changed: "+field)
    if old.get("expected_guided_steps")!=list(steps):
        raise ValueError("Authored route inventory changed")
    old_sha=old.get("commit","")
    new_sha=manifest.get("commit","")
    if not all(re.fullmatch(r"[0-9a-f]{40}",v or "") for v in (old_sha,new_sha)):
        raise ValueError("Unknown source/current Git commit")
    def git(*args):
        return subprocess.check_output(["git",*args],cwd=root,text=True,timeout=30)
    if git("status","--porcelain","--","course","scripts").strip():
        raise ValueError("Resume requires a clean course checkout")
    changed=git("diff","--name-only",old_sha,new_sha,"--","course").splitlines()
    if any(not name.endswith(".py") or name.startswith(("course/authoring/","course/content/","course/scoring/","course/assessments/")) for name in changed):
        raise ValueError("Authored course data changed; run fresh acceptance")
    turns=max((r.get("turn",0) for r in actions if type(r.get("turn")) is int),default=0)
    # A probe number may have been allocated before a failed student response.
    # Preserve that gap rather than overwrite any historical event.
    session=starts[-1]["session"]
    remaining_sessions=manifest["sessions"]-session
    remaining_requests=manifest["max_requests"]-report["recorded_provider_attempts"]
    # Debit both the known estimate and the provider reserve for unknown usage.
    remaining_budget=Decimal(manifest["budget_usd_estimate"])-Decimal(report["budget_accounted_usd"])
    if remaining_sessions<=0 or turns>=manifest["max_turns"] or remaining_requests<3*remaining_sessions or remaining_budget<Decimal(".001")*remaining_sessions:
        raise ValueError("No remaining acceptance allowance")
    return {"source_commit":old_sha,"source_session":session,"source_turn":turns,
            "remaining_sessions":remaining_sessions,"remaining_requests":remaining_requests,
            "remaining_budget":str(remaining_budget),
            "prior_completed":report["route_coverage"]["completed"],
            "prior_accounted":report["route_coverage"]["completed"]+report["route_coverage"]["adaptively_skipped"]}

def copy_resume(source,destination,expected):
    from course.session_lock import session_lock
    source=run_directory(source)
    destination=run_directory(destination)
    if source==destination:raise ValueError("Resume copy must be a new directory")
    db=source/"learner.sqlite"
    if not db.is_file() or db.is_symlink():raise ValueError("Missing original synthetic database")
    with session_lock(db):
        actions=read_rows(source/"actions.jsonl")
        if not actions or actions[-1].get("kind")!="run_end":
            raise ValueError("Source run is not closed")
        old_ends=[r for r in actions if r.get("kind")=="session_end"]
        if not old_ends or old_ends[-1]["session"]!=expected["source_session"]:
            raise ValueError("Source run changed during resume preparation")
        # SQLite backup includes committed WAL data, without copying sidecar
        # locks or an inconsistent pair of files.
        uri=db.as_uri()+"?mode=ro"
        original=sqlite3.connect(uri,uri=True)
        target=sqlite3.connect(destination/"learner.sqlite")
        try:
            profiles=original.execute("SELECT id,name FROM ui_profiles WHERE name='Synthetic Voice Beta'").fetchall()
            active=original.execute("SELECT active FROM ui_profile_state WHERE singleton=1").fetchone()
            if len(profiles)!=1 or not active or active[0]!=profiles[0][0]:
                raise ValueError("Source is not an active synthetic learner")
            original.backup(target)
            if target.execute("PRAGMA quick_check").fetchone()!=("ok",):
                raise ValueError("Synthetic database integrity check failed")
        finally:
            target.close()
            original.close()
        for file in sorted(source.glob("*.jsonl"))+sorted((source/"audio").glob("*.wav")):
            if file.is_symlink() or not file.is_file():
                raise ValueError("Unexpected source log/audio")
            shutil.copyfile(file,destination/file.relative_to(source))
        sync_json(destination/"resume-source-manifest.json",json.loads((source/"manifest.json").read_text(encoding="utf-8")))
