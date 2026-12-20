"""Opt-in local beta observations; no responses, prompts, secrets or audio."""
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import re
import time

STAGES={"provider","tts","microphone","stt","transcript_confirmation","phoneme_hint",
        "audio_playback","teach","present","answer","voice_attempt","skip","provider_switch","session_end","guided_step","tutor_route","tutor_decision","short_model_asr"}
STATUSES={"ok","error","interrupted","recorded","ungraded","skipped","pending","presented","resumed","completed"}
# Terminal outcomes are not generic per-stage statuses.
SESSION_END_STATUSES={"interrupted","completed","pending","provider_failed","context_unavailable","error"}
RATINGS={"demonstrated","partial","not_demonstrated","ungraded"}
ROUTES={"exact","equivalent","form_focus","skip","replay","continue","local_help","semantic","practice_match","practice_semantic"}
DECISIONS={"accept","correct","help","clarify","aside","unavailable"}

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
              repeated=None,assisted=None,route=None,decision=None):
        valid=SESSION_END_STATUSES if stage=="session_end" else STATUSES
        if self.closed or stage not in STAGES or status not in valid:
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
        if (route is not None and (stage!="tutor_route" or route not in ROUTES)) or (decision is not None and (stage!="tutor_decision" or decision not in DECISIONS)):
            raise ValueError("Invalid tutor routing metadata")
        row={"type":"event","stage":stage,"status":status,
             "elapsed_ms":round((time.monotonic()-self.start)*1000)}
        for k,v in (("task_id",task_id),("provider",provider),("duration_ms",duration_ms),
                    ("rating",rating),("repeated",repeated),("assisted",assisted),("route",route),("decision",decision)):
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
    def record_capture_signal(self,pcm):
        """Passive scalar diagnostics of the actual 16 kHz PCM entering ASR.

        Not a VAD, confidence score or filter. No waveform, transcript,
        device identifiers, target, or inferred language is stored.
        """
        if self.closed:
            raise ValueError("Report closed")
        row={"type":"capture_signal","elapsed_ms":round((time.monotonic()-self.start)*1000),
             "received":bool(pcm)}
        if pcm:
            if not isinstance(pcm,bytes) or len(pcm)%2 or len(pcm)>120*32000:
                raise ValueError("Invalid diagnostic PCM")
            import numpy as np
            x=np.frombuffer(pcm,dtype="<i2").astype(np.float64)/32768.
            def rms(a):
                return round(float(np.sqrt(np.mean(a*a))),6)
            frame=320
            usable=len(x)//frame*frame
            edges=x[:min(1600,len(x))],x[-min(1600,len(x)):]
            block_rms=np.sqrt(np.mean(x[:usable].reshape(-1,frame)**2,axis=1)) if usable else None
            row.update(samples=len(x),duration_ms=round(len(x)/16),
                       rms=rms(x),head_rms=rms(edges[0]),tail_rms=rms(edges[1]),
                       rms_p85=round(float(np.quantile(block_rms,.85)),6) if usable else rms(x),
                       peak=round(float(np.max(np.abs(x))),6),
                       clipped_samples=int(np.count_nonzero(np.abs(x)>=.999)),
                       flat=bool(x.min()==x.max()))
        self._write(row)

    def record_usage(self,request_counts,usage):
        """Transport counts and known billed-token usage; never log raw provider data."""
        if self.closed:
            raise ValueError("Report closed")
        counts={k:request_counts.get(k,0) for k in ("local","deepseek")}
        if any(type(n) is not int or n<0 for n in counts.values()):
            raise ValueError("Invalid request counts")
        row={"type":"usage","transport_attempts":counts}
        if isinstance(usage,dict):
            keys=("requests","prompt_tokens","cached_prompt_tokens","completion_tokens","unknown_requests")
            values={k:usage.get(k) for k in keys}
            if all(type(n) is int and n>=0 for n in values.values()) and values["cached_prompt_tokens"]<=values["prompt_tokens"]:
                row["cloud_tokens"]=values
            # The installed adapter reports an estimate, not the actual invoice.
            import math
            for key in ("estimated_peak_usd","unknown_reserve_usd"):
                value=usage.get(key)
                if type(value) in (int,float) and math.isfinite(value) and value>=0:
                    row[key]=value
        self._write(row)

    def close(self):
        if not self.closed:
            self.stream.close()
            self.closed=True
