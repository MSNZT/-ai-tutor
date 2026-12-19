"""Bounded shareable synthetic report. Never changes the original full archive."""
import json
from pathlib import Path
import zipfile
from voice_beta_journal import read_rows

MAX_RAW_BYTES=100*1024*1024

def export_diagnostic(directory,target,*,max_bytes=MAX_RAW_BYTES):
    directory=Path(directory)
    target=Path(target)
    logs=sorted((*directory.glob("*.json"),*directory.glob("*.jsonl")))
    summary=json.loads((directory/"summary.json").read_text(encoding="utf-8"))
    gaps=set(summary["route_coverage"].get("diagnostic_model_unverified",[]))
    actions=read_rows(directory/"actions.jsonl")
    tasks={(r["session"],r["turn"]):r.get("task") for r in actions if r.get("kind")=="probe"}
    selected=[]
    for task in sorted(gaps):
        files=[]
        for r in actions:
            if r.get("kind")=="student_audio" and tasks.get((r["session"],r["turn"]))==task:
                name=r.get("file","")
                if Path(name).name==name and name.startswith("student-") and name.endswith(".wav"):
                    files.append(directory/"audio"/name)
        selected.extend(files[-3:])
    for pattern in ("student-*.wav","tutor-*.wav"):
        selected.extend(sorted((directory/"audio").glob(pattern))[-40:])
    used=sum(f.stat().st_size for f in logs)
    if used>max_bytes:
        raise ValueError("Diagnostic logs exceed export limit")
    included=[]
    with zipfile.ZipFile(target,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=3) as z:
        for f in logs:
            z.write(f,f.relative_to(directory))
        for f in dict.fromkeys(selected):
            if not f.is_file() or f.is_symlink():
                continue
            size=f.stat().st_size
            if used+size>max_bytes:
                continue
            name=str(f.relative_to(directory))
            z.write(f,name)
            included.append(name)
            used+=size
        z.writestr("diagnostic-export.json",json.dumps({
            "scope":"logs plus selected synthetic WAV; original full archive is required for exact replay",
            "audio_files":included,"raw_bytes":used},ensure_ascii=False))
