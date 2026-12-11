"""Opt-in local beta observations; no responses, prompts, secrets or audio."""
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import re
import time

STAGES={"provider","tts","microphone","stt","transcript_confirmation","phoneme_hint",
        "audio_playback","teach","present","answer","voice_attempt","skip","provider_switch","session_end","guided_step"}
STATUSES={"ok","error","interrupted","recorded","ungraded","skipped","pending","presented","resumed","completed"}
RATINGS={"demonstrated","partial","not_demonstrated","ungraded"}

class BetaReport:
    def __init__(self,path,course,level,phase,*,db):
        path=Path(path).resolve()
        if path.is_relative_to(course.package.root) or path==Path(db).resolve():
            raise ValueError("Keep beta report separate from course and learner DB")
        if level not in course.trajectory:
            raise ValueError("Unknown level")
        if phase is not None:
            course.phase_outcomes(level,phase)
        path.parent.mkdir(parents=True,exist_ok=True)
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        self.stream=os.fdopen(fd,"w",encoding="utf-8")
        self.start=time.monotonic()
        self.closed=False
        self._write({"type":"header","schema_version":1,"course_version":course.version,
                     "manifest_sha256":course.manifest_hash,"level":level,"phase":phase,
                     "started_at":datetime.now(timezone.utc).isoformat(),
                     "purpose":"formative_beta_not_proficiency_evidence"})
    def _write(self,row):
        self.stream.write(json.dumps(row,ensure_ascii=False,separators=(",",":"))+"\n")
        self.stream.flush()
    def event(self,stage,status,*,task_id=None,provider=None,duration_ms=None,rating=None,
              repeated=None,assisted=None):
        if self.closed or stage not in STAGES or status not in STATUSES:
            raise ValueError("Invalid beta event")
        if task_id is not None and (not isinstance(task_id,str) or not re.fullmatch(r"task\.[a-z0-9._]+",task_id)):
            raise ValueError("Invalid beta task identity")
        if provider is not None and (not isinstance(provider,str) or not re.fullmatch(r"(deepseek|local):[a-zA-Z0-9._-]{1,80}",provider)):
            raise ValueError("Invalid beta provider identity")
        if duration_ms is not None and (type(duration_ms) is not int or duration_ms<0):
            raise ValueError("Invalid beta duration")
        if rating is not None and rating not in RATINGS:
            raise ValueError("Invalid beta rating")
        if any(x is not None and type(x) is not bool for x in (repeated,assisted)):
            raise ValueError("Explicit beta flags required")
        row={"type":"event","stage":stage,"status":status,
             "elapsed_ms":round((time.monotonic()-self.start)*1000)}
        for k,v in (("task_id",task_id),("provider",provider),("duration_ms",duration_ms),
                    ("rating",rating),("repeated",repeated),("assisted",assisted)):
            if v is not None:
                row[k]=v
        self._write(row)
    def measure(self,stage,operation,*,task_id=None,provider=None):
        start=time.monotonic()
        status="ok"
        try:
            return operation()
        except KeyboardInterrupt:
            status="interrupted"
            raise
        except BaseException:
            status="error"
            raise
        finally:
            self.event(stage,status,task_id=task_id,provider=provider,
                       duration_ms=round((time.monotonic()-start)*1000))
    def close(self):
        if not self.closed:
            self.stream.close()
            self.closed=True
