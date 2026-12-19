"""Durable opt-in traces for the synthetic voice beta, not production profiles."""
import json
import os
from pathlib import Path
import tempfile
import time
import wave
import io

MARKER=".voice-beta-run-v1"

def sync_bytes(path,raw):
    """Atomic replacement: a power loss may lose the last rename, not old logs."""
    path=Path(path)
    fd,tmp=tempfile.mkstemp(prefix=".partial-",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp,path)
        try:
            dfd=os.open(path.parent,os.O_RDONLY)
            try:os.fsync(dfd)
            finally:os.close(dfd)
        except OSError:
            pass
    finally:
        Path(tmp).unlink(missing_ok=True)

def sync_json(path,row):
    sync_bytes(path,(json.dumps(row,ensure_ascii=False,indent=2,allow_nan=False)+"\n").encode("utf-8"))

class Journal:
    def __init__(self,path,secret=None):
        self.path=Path(path)
        self.secret=secret if isinstance(secret,str) and len(secret)>=8 else None
        self.start=time.monotonic()

    def redact(self,value):
        if isinstance(value,str):
            return value.replace(self.secret,"[REDACTED]") if self.secret else value
        if isinstance(value,list):
            return [self.redact(v) for v in value]
        if isinstance(value,dict):
            return {self.redact(k):self.redact(v) for k,v in value.items()}
        return value

    def write(self,kind,**fields):
        row=self.redact({"kind":kind,"unix_time":time.time(),
                         "elapsed_s":round(time.monotonic()-self.start,4),**fields})
        raw=(json.dumps(row,ensure_ascii=False,allow_nan=False,separators=(",",":"))+"\n").encode("utf-8")
        fd=os.open(self.path,os.O_WRONLY|os.O_CREAT|os.O_APPEND,0o600)
        with os.fdopen(fd,"ab") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())

def read_rows(path):
    """Recover every complete row even after a hard kill or truncated last line."""
    if not Path(path).exists():return []
    rows=[]
    for line in Path(path).read_bytes().splitlines():
        try:
            obj=json.loads(line)
            if isinstance(obj,dict):rows.append(obj)
        except (ValueError,UnicodeError):
            continue
    return rows

def run_directory(path):
    path=Path(path)
    if path.is_symlink():raise ValueError("Beta run directory may not be a symlink")
    path=path.resolve(strict=True)
    marker=path/MARKER
    if marker.is_symlink() or not marker.is_file() or marker.read_text(encoding="utf-8").strip()!="synthetic-only":
        raise ValueError("Use the voice beta runner to create a fresh synthetic directory")
    for name in ("learner.sqlite","audio","spool","cache"):
        if (path/name).is_symlink():raise ValueError("Unexpected symlink in beta run")
    return path

def wav_bytes(pcm,rate=16000):
    if not isinstance(pcm,bytes) or not pcm or len(pcm)%2:raise ValueError("Expected PCM16")
    out=io.BytesIO()
    with wave.open(out,"wb") as w:
        w.setnchannels(1);w.setsampwidth(2);w.setframerate(rate);w.writeframes(pcm)
    return out.getvalue()
