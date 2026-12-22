#!/usr/bin/env python3
"""Interruptible real-audio beta driver for the existing desktop bridge.

No fake STT/LLM decisions, no real learner DB. Run locally on macOS.
"""
import argparse
from collections import Counter
from decimal import Decimal, InvalidOperation
import json
import os
from pathlib import Path
import queue
import re
import secrets
import signal
import statistics
import subprocess
import sys
import threading
import time
import unicodedata

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from voice_beta_journal import MARKER,Journal,sync_bytes,sync_json,read_rows,run_directory,wav_bytes
from report_paths import resolve_report_path

class StopRun(Exception):pass

def normalized(text):
    text=unicodedata.normalize("NFKC",text).casefold().replace("’","'")
    return " ".join(re.findall(r"[\w']+",text))

def word_distance(left,right):
    a=normalized(left).split();b=normalized(right).split()
    dp=list(range(len(b)+1))
    for i,x in enumerate(a,1):
        next_row=[i]
        for j,y in enumerate(b,1):
            next_row.append(min(dp[j]+1,next_row[-1]+1,dp[j-1]+int(x!=y)))
        dp=next_row
    return dp[-1],len(a)

def numeric_exact(left,right):
    from course.lesson_planner import spoken_normalize
    return spoken_normalize(left,include_spelling=False)==spoken_normalize(right,include_spelling=False)

def provider_accounting(path):
    attempts=0
    cost=Decimal(0)
    reserve=Decimal(0)
    cost_unknown=False
    complete=True
    def money(value):
        if type(value) not in (int,float):
            raise ValueError("Missing or invalid provider amount")
        amount=Decimal(str(value))
        if not amount.is_finite() or amount<0:
            raise ValueError("Invalid provider amount")
        return amount
    for file in sorted(path.glob("provider-*.jsonl")):
        rows=read_rows(file)
        requests=[r for r in rows if r.get("kind")=="request"]
        usage=[r for r in rows if r.get("kind")=="usage"]
        if requests and (not usage or requests[-1].get("call")!=usage[-1].get("call")):
            complete=False
            cost_unknown=True
        if not usage:
            continue
        last=usage[-1]
        count=last.get("attempts",{}).get("deepseek")
        if type(count) is not int or count<0:
            complete=False
            cost_unknown=True
            continue
        attempts+=count
        if not count:
            continue
        value=last.get("usage")
        try:
            if not isinstance(value,dict):
                raise ValueError("Missing usage")
            known=money(value.get("estimated_peak_usd"))
            cost+=known
            unknown=value.get("unknown_requests")
            if type(unknown) is not int or not 0<=unknown<=count:
                raise ValueError("Invalid unknown request count")
            if unknown:
                cost_unknown=True
                held=money(value.get("unknown_reserve_usd"))
                if held<=0:
                    raise ValueError("Missing reserve for unknown usage")
                reserve+=held
        except (ValueError,InvalidOperation):
            complete=False
            cost_unknown=True
    return {"recorded_provider_attempts":attempts,
            "estimated_cost_usd":round(float(cost),9),
            "unknown_usage_reserve_usd":float(reserve),
            "budget_accounted_usd":str(cost+reserve),
            "budget_accounting_complete":complete,
            "cost_incomplete_or_unknown":cost_unknown}

def read_report(path):
    events=read_rows(path/"protocol.jsonl")
    actions=read_rows(path/"actions.jsonl")
    probes=[r for r in actions if r.get("kind")=="probe"]
    asr=[r for r in actions if r.get("kind")=="asr"]
    observed={(r["session"],r["turn"]) for r in asr}
    delivered={(r["session"],r["turn"]) for r in actions if r.get("kind")=="audio_delivered"}
    counts=Counter(r["condition"] for r in probes)
    per_condition={}
    for condition in sorted(counts):
        rows=[r for r in asr if r["condition"]==condition and r["reference_words"]>0]
        per_condition[condition]={"prepared_probes":counts[condition],"delivered_probes":sum(p["condition"]==condition and (p["session"],p["turn"]) in delivered for p in probes),"nonempty_reference_asr_events":len(rows),
            "normalized_exact":sum(r["exact"] for r in rows),
            "numeric_equivalent_exact":sum(numeric_exact(r["intended"],r["recognized"]) for r in rows if isinstance(r.get("intended"),str) and isinstance(r.get("recognized"),str)),
            "word_errors":sum(r["word_errors"] for r in rows),
            "reference_words":sum(r["reference_words"] for r in rows)}
    timings={}
    completed=[]
    metric_files=sorted(path.glob("metrics-*.jsonl"))
    for file in metric_files:
        for r in read_rows(file):
            if r.get("type")=="event" and isinstance(r.get("duration_ms"),int):
                timings.setdefault(r["stage"],[]).append(r["duration_ms"])
            if r.get("stage")=="guided_step" and r.get("status")=="completed":
                completed.append({"session":file.stem,"task":r.get("task_id"),"assisted":r.get("assisted")})
    timing_summary={}
    for stage,values in timings.items():
        values.sort()
        timing_summary[stage]={"n":len(values),"median_ms":statistics.median(values),
                               "p95_ms":values[max(0,(95*len(values)+99)//100-1)],"max_ms":values[-1]}
    accounting=provider_accounting(path)
    # A committed guided step is stronger evidence than a UI task change.
    # A flagged turn still requires inspection of the actual ASR and rubric.
    timeline=sorted(events+actions,key=lambda r:r.get("unix_time",0))
    last={}
    candidates=[]
    for r in timeline:
        session=r.get("session")
        if r.get("kind")=="probe":last[session]=r
        if r.get("kind")=="command" and r.get("action") in ("answer","continue","skip","accept_model"):
            last.pop(session,None)
        e=r.get("event_data",{})
        if e.get("event")=="beta_step" and e.get("status")=="completed":
            p=last.pop(session,None)
            token=e.get("task_id")
            if (p and token=="task.guided."+str(p.get("task"))
                    and (session,p["turn"]) in delivered and p.get("expected") in ("reject","no_advance")):
                recognition=next((x for x in reversed(asr) if (x["session"],x["turn"])==(session,p["turn"])),None)
                candidates.append({"session":session,"turn":p["turn"],"task":p["task"],
                                   "expected":p["expected"],"text":p["text"],"condition":p["condition"],
                                   "recognized":recognition["recognized"] if recognition else None,
                                   "asr_exact":recognition["exact"] if recognition else None,
                                   "note":"Review ASR and rubric; not a confirmed false accept"})
    stop=[r for r in actions if r.get("kind")=="run_end"]
    manifest=json.loads((path/"manifest.json").read_text(encoding="utf-8"))
    expected=set(manifest.get("expected_guided_steps",[]))
    by_status={}
    for row in events:
        event=row.get("event_data",{})
        token=event.get("task_id")
        if event.get("event")=="beta_step" and isinstance(token,str) and token.startswith("task.guided."):
            by_status.setdefault(event.get("status"),set()).add(token.removeprefix("task.guided."))
    accounted=(by_status.get("completed",set())|by_status.get("skipped",set()))&expected
    final_route=any(r.get("event_data",{}).get("event")=="summary"
                    and r["event_data"].get("reason")=="guided_route_complete"
                    and not r["event_data"].get("next_phase_title") for r in events)
    coverage={"expected":len(expected),"presented":len(by_status.get("presented",set())&expected),
              "completed":len(by_status.get("completed",set())&expected),
              "adaptively_skipped":len((by_status.get("skipped",set())-by_status.get("completed",set()))&expected),
              "missing":sorted(expected-accounted),"final_route_summary":final_route,
              "route_accounted":bool(expected) and accounted==expected and final_route}
    unverified=sorted({r["task"] for r in actions if r.get("kind")=="diagnostic_model_unverified" and r.get("task") in expected})
    coverage["diagnostic_model_unverified"]=unverified
    coverage["strict_route_passed"]=coverage["route_accounted"] and not unverified
    return {"scope":"synthetic real-audio beta; not human proficiency or calibrated pronunciation evaluation",
            "status":stop[-1]["status"] if stop else "partial_or_running",
            "mode":manifest["mode"],"scenario":manifest["scenario"],
            "route_coverage":coverage,"tts_backend_requested":manifest.get("tts_backend"),
            "voice_requested":manifest.get("vox_voice"),
            "optional_skips":sum(r.get("kind")=="command" and r.get("action") in ("skip","stop") for r in actions),
            "probes_prepared":len(probes),"probes_delivered":len(delivered),"asr_events":len(asr),
            "delivered_without_asr_event":sum(key not in observed for key in delivered),
            "prepared_but_not_delivered":sum((p["session"],p["turn"]) not in delivered for p in probes),
            "conditions":dict(counts),"asr_by_condition":per_condition,
            "completed_step_events":completed,"review_candidates":candidates,
            "timing":timing_summary,**accounting,
            "session_summaries":[r for r in actions if r.get("kind")=="session_end"],
            "manual_review_required":True,
            "limitations":["Synthetic text chosen by scripted student, not a human listening comprehension trial",
                           "Physical audio depends on actual room, OS devices and volume",
                           "Word-error metric is normalized orthographic distance, not phoneme scoring",
                           "Native mode captures recognizer input but not a separate tutor-output WAV",
                           "No native Swift GUI clicks, LAN browser gestures or independent mastery test"]}

class Run:
    def __init__(self,args,directory,key):
        self.args=args;self.path=directory
        self.actions=Journal(directory/"actions.jsonl",key)
        self.protocol=Journal(directory/"protocol.jsonl",key)
        self.stderr=Journal(directory/"stderr.jsonl",key)
        self.resources=Journal(directory/"resources.jsonl")
        self.stop_reason=None
        self.started=time.monotonic()
        self.process=None
        self.session=0;self.turn=0
        self.last_probe=None
        self.last_sample=0.
        self.reader_error=None
        self.events=queue.Queue()
        self.last_event=time.monotonic()
        self.paused_at=set()
        self.key=key
        self.final_route=False

    def request_stop(self,reason):
        if self.stop_reason is None:self.stop_reason=reason

    def check(self):
        if (self.path/"STOP").exists():self.request_stop("stop_file")
        if time.monotonic()-self.started>=self.args.max_minutes*60:self.request_stop("time_limit")
        if self.stop_reason:raise StopRun(self.stop_reason)
        if self.reader_error:raise RuntimeError(self.reader_error)
        if self.process and time.monotonic()-self.last_sample>=5:
            self.last_sample=time.monotonic()
            try:
                raw=subprocess.check_output(["ps","-o","rss=,%cpu=","-p",str(self.process.pid)],
                                            timeout=2,text=True).split()
                if len(raw)==2:self.resources.write("process_sample",session=self.session,
                                                   rss_kib=int(raw[0]),cpu_percent=float(raw[1]))
            except (OSError,ValueError,subprocess.SubprocessError):pass

    @staticmethod
    def kill_group(process,sig):
        try:os.killpg(process.pid,sig)
        except ProcessLookupError:pass

    def utility(self,args,*,capture=False,timeout=30):
        self.check()
        # The stdout of say -v '?' is small; use a temp file to avoid pipe
        # backpressure and terminate helpers on Ctrl+C/STOP.
        import tempfile
        with tempfile.TemporaryFile() as output:
            process=subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=output,
                                     stderr=subprocess.DEVNULL,start_new_session=True)
            deadline=time.monotonic()+timeout
            try:
                while process.poll() is None:
                    self.check()
                    if time.monotonic()>deadline:raise TimeoutError("Utility timeout: "+args[0])
                    time.sleep(.05)
                if process.returncode:raise RuntimeError("Utility failed: "+args[0]+" ("+str(process.returncode)+")")
                output.seek(0)
                return output.read() if capture else b""
            finally:
                if process.poll() is None:
                    self.kill_group(process,signal.SIGTERM)
                    try:process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        self.kill_group(process,signal.SIGKILL);process.wait()

    def send(self,action,token=None,text=""):
        msg={"action":action}
        if token is not None:msg.update(id=token,text=text)
        self.actions.write("command",session=self.session,turn=self.turn,**msg)
        self.process.stdin.write(json.dumps(msg,ensure_ascii=False)+"\n")
        self.process.stdin.flush()
        if action in ("answer","continue","skip","accept_model","defer","question_text","answer_text"):
            self.last_probe=None

    def reader(self,stream,journal,is_protocol):
        try:
            for line in stream:
                if is_protocol:
                    try:event=json.loads(line)
                    except ValueError:
                        journal.write("invalid_protocol",session=self.session,text=line[:2000])
                        continue
                    if not isinstance(event,dict):continue
                    journal.write("protocol",session=self.session,event_data=event)
                    self.events.put(event)
                else:
                    journal.write("stderr",session=self.session,text=line.rstrip()[:8000])
        except BaseException as exc:
            self.reader_error="Reader failed: "+type(exc).__name__
        finally:
            if is_protocol:self.events.put(None)

    def shutdown_child(self,threads):
        p=self.process
        if p is None:return
        try:
            if p.poll() is None:
                try:self.send("finish")
                except (OSError,ValueError):pass
                try:p.stdin.close()
                except (OSError,ValueError):pass
                try:p.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    self.actions.write("forced_termination",session=self.session,signal="SIGTERM")
                    self.kill_group(p,signal.SIGTERM)
                    try:p.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        self.kill_group(p,signal.SIGKILL);p.wait()
            for t in threads:t.join(timeout=3)
        finally:
            self.actions.write("child_exit",session=self.session,code=p.poll())
            for f in (p.stdin,p.stdout,p.stderr):
                if f is not None:
                    try:f.close()
                    except OSError:pass
            self.process=None
        return p.returncode

    def speech(self,event,student,voice):
        from voice_beta_audio import metrics
        if (self.args.pause_every and self.turn and self.turn%self.args.pause_every==0
                and self.turn not in self.paused_at):
            self.paused_at.add(self.turn)
            self.actions.write("intentional_pause",session=self.session,turn=self.turn,task=student.task)
            self.send("pause")
            return
        if self.turn>=self.args.max_turns:raise StopRun("turn_limit")
        self.turn+=1
        probe=student.spoken()
        probe.update(session=self.session,turn=self.turn,task=student.task,
                     cue_index=student.cue_index)
        self.last_probe=probe
        # Persist intent BEFORE any audio synthesis or playback. A stopped
        # run may contain a prepared but not delivered probe; labels differ.
        self.actions.write("probe",**probe)
        print(f"[{self.session}:{self.turn}] {student.task} | {probe['label']} | {probe['condition']} | {probe['text']!r}",flush=True)
        render_start=time.monotonic()
        from course.short_transcript import spelling_task
        step=student.steps.get(student.task,{})
        variant=max(0,student.attempts.get((student.task,student.cue_index),1)-1)
        pcm=voice.render(probe["text"],probe["condition"],self.args.seed+self.turn,
                         spelling=spelling_task(step),variant=variant)
        path=self.path/"audio"/f"student-{self.session:03d}-{self.turn:05d}.wav"
        sync_bytes(path,wav_bytes(pcm))
        self.actions.write("student_audio",session=self.session,turn=self.turn,file=path.name,render_seconds=round(time.monotonic()-render_start,4),**metrics(pcm))
        if event.get("kind")=="remote_capture":
            if len(pcm)>event["max_seconds"]*32000:raise ValueError("Student WAV exceeds capture limit")
            name=secrets.token_hex(16)+".pcm"
            spool=self.path/"spool"/name
            sync_bytes(spool,pcm)
            self.send("upload",event["id"],name)
        else:
            self.utility(["afplay",str(path)],timeout=max(15,len(pcm)/32000+10))
            if event.get("event")=="capture":
                self.send("submit_voice",event["id"])
        self.actions.write("audio_delivered",session=self.session,turn=self.turn)

    def session_run(self,student,voice,per_budget,per_requests):
        a=self.args
        self.events=queue.Queue();self.reader_error=None;self.last_probe=None
        command=[str(a.voice_root/".venv/bin/python"),"-u",str(ROOT/"scripts/course_desktop_bridge.py"),
                 "--voice-root",str(a.voice_root),"--provider","deepseek","--share-transcript","--confirm",
                 "--beta-run-dir",str(self.path),"--beta-session",str(self.session),
                 "--beta-budget",str(per_budget),"--beta-max-requests",str(per_requests),
                 "--silence-ms",str(a.silence_ms),"--tts-backend",a.tts_backend,
                 "--vox-voice",a.vox_voice]
        if a.mode=="pcm":command+=["--remote-spool",str(self.path/"spool")]
        if a.cache_tutor_tts and a.mode=="pcm":command+=["--beta-cache-tutor-tts"]
        if a.mode=="native-vad":command+=["--auto-send"]
        assets=ROOT/"data/course-beta-audio45"
        if (assets/"reviewed.json").is_file():command+=["--asset-root",str(assets),"--reviewed-index",str(assets/"reviewed.json")]
        self.actions.write("session_start",session=self.session,mode=a.mode,budget=str(per_budget),request_limit=per_requests)
        env=dict(os.environ,HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1")
        if self.key:env["DEEPSEEK_API_KEY"]=self.key
        self.process=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                                      text=True,encoding="utf-8",errors="replace",bufsize=1,cwd=ROOT,
                                      env=env,start_new_session=True)
        threads=[threading.Thread(target=self.reader,args=(self.process.stdout,self.protocol,True),daemon=True),
                 threading.Thread(target=self.reader,args=(self.process.stderr,self.stderr,False),daemon=True)]
        for t in threads:t.start()
        self.last_event=time.monotonic()
        reason=None
        tutor_audio=0
        try:
            while True:
                self.check()
                try:event=self.events.get(timeout=.25)
                except queue.Empty:
                    if time.monotonic()-self.last_event>a.idle_timeout:raise StopRun("worker_idle_timeout")
                    continue
                if event is None:break
                self.last_event=time.monotonic()
                kind=event.get("event")
                if kind=="task":student.task_event(event)
                elif kind=="beta_step" and event.get("status")=="presented":
                    student.task_event({"id":event.get("task_id") or ""})
                elif kind=="tutor":student.tutor_event(event.get("text",""))
                elif kind=="summary":
                    reason=event.get("reason")
                    self.final_route=reason=="guided_route_complete" and not event.get("next_phase_title")
                elif kind=="phase" and event.get("phase")=="paused":
                    # No audio or stale request submission while paused.
                    self.check()
                    self.send("resume")
                elif kind=="error":
                    self.actions.write("worker_error",session=self.session,text=event.get("text",""))
                elif kind=="beta_transcript_candidate":
                    if self.last_probe and event.get("input_mode") not in ("written","question"):
                        p=self.last_probe;text=event.get("text","")
                        distance,n=word_distance(p["text"],text)
                        self.actions.write("asr",session=self.session,turn=p["turn"],task=p["task"],
                                           condition=p["condition"],intended=p["text"],recognized=text,
                                           exact=normalized(text)==normalized(p["text"]),word_errors=distance,
                                           reference_words=n,automatic=bool(event.get("automatic")))
                elif kind in ("capture","beta_vad_ready"):
                    self.speech(event,student,voice)
                elif kind=="request":
                    request=event["kind"];token=event["id"];actions=event["actions"]
                    if request=="start":self.send("start",token)
                    elif request=="remote_playback":
                        name=event["audio"]
                        if not re.fullmatch(r"[a-f0-9]{32}\.wav",name):raise ValueError("Invalid tutor WAV name")
                        raw=(self.path/"spool"/name).read_bytes()
                        tutor_audio+=1
                        target=self.path/"audio"/f"tutor-{self.session:03d}-{tutor_audio:05d}.wav"
                        sync_bytes(target,raw)
                        self.actions.write("tutor_audio",session=self.session,file=target.name,
                                           duration=event.get("duration"),task=student.task)
                        if a.listen:self.utility(["afplay",str(target)],timeout=event["duration"]+10)
                        self.send("played",token)
                        student.playback_ack()
                    elif request=="remote_capture":self.speech(event,student,voice)
                    elif request=="confirm":
                        actual=event.get("text","")
                        if not isinstance(actual,str):raise ValueError("Invalid ASR confirmation")
                        matches=bool(self.last_probe and normalized(actual)==normalized(self.last_probe["text"]))
                        accept=bool(actual.strip()) and (a.asr_policy=="asr" or matches)
                        # NEVER replace the actual ASR string with the oracle.
                        self.actions.write("confirmation",session=self.session,turn=self.turn,
                                           actual=actual,matched_reference=matches,accepted=accept,
                                           policy=a.asr_policy)
                        self.send("confirm" if accept else "discard",token,actual if accept else "")
                    else:
                        action,text=student.board(event)
                        if action not in actions:raise ValueError("Invalid selected action")
                        if action=="accept_model":
                            self.actions.write("diagnostic_model_unverified",session=self.session,turn=self.turn,task=student.task,
                                               reason="actual model delivered but vocal response not verified")
                            print("UNVERIFIED MODEL:",student.task,flush=True)
                        self.send(action,token,text)
                self.check()
        finally:
            code=self.shutdown_child(threads)
            self.actions.write("session_end",session=self.session,reason=reason or "interrupted_or_pending",exit_code=code)
        if code!=0:raise RuntimeError("Tutor worker exited with "+str(code))
        if any(r.get("kind")=="request_limit" for r in read_rows(self.path/f"provider-{self.session:03d}.jsonl")):
            raise StopRun("provider_request_limit")
        return reason

def inventory():
    from course.reader import CoursePackage
    from course.learning import PracticeCourse
    from course.lesson_planner import LessonPlan,route_registry
    course=PracticeCourse(CoursePackage(ROOT/"course",allow_draft=True))
    result={}
    for level,phase in route_registry(course):
        if level=="A0":
            plan=LessonPlan(course,level,phase)
            result.update({sid:step for sid,(_,step) in plan.steps.items()})
    return result

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--voice-root",type=Path,default=ROOT)
    parser.add_argument("--output-root",type=Path,default=Path.home()/"ai-tutor-validation"/"voice-beta")
    parser.add_argument("--mode",choices=("pcm","native","native-vad"),default="pcm")
    parser.add_argument("--scenario",choices=("clean","stress","language","acoustic","acceptance"),default="stress")
    parser.add_argument("--config-root",type=Path,default=ROOT,help="Existing checkout for local .env only")
    parser.add_argument("--tts-backend",choices=("voxcpm2","supertonic"),default=os.environ.get("AI_TUTOR_TTS_BACKEND","supertonic"))
    parser.add_argument("--vox-voice",choices=("daniel-friendly","puck"),default=os.environ.get("AI_TUTOR_VOX_VOICE","daniel-friendly"))
    parser.add_argument("--require-full-route",action="store_true",help="Nonzero exit if the entire authored A0 route is not accounted for")
    parser.add_argument("--archive",type=Path,help="Save logs and synthetic audio, excluding SQLite, cache and spool")
    parser.add_argument("--no-diagnostic-export",action="store_true",help="Disable compact companion archive")
    parser.add_argument("--script",type=Path)
    parser.add_argument("--seed",type=int,default=42)
    parser.add_argument("--voice-en")
    parser.add_argument("--voice-ru")
    parser.add_argument("--sessions",type=int,default=3)
    parser.add_argument("--max-turns",type=int,default=60)
    parser.add_argument("--pause-every",type=int,default=7,help="Exercise pause/resume after N speech attempts; 0 disables")
    parser.add_argument("--max-minutes",type=float,default=15)
    parser.add_argument("--max-requests",type=int,default=90)
    parser.add_argument("--budget",default="0.10")
    parser.add_argument("--idle-timeout",type=float,default=180)
    parser.add_argument("--silence-ms",type=int,choices=(1500,2500,4000),default=2500)
    parser.add_argument("--asr-policy",choices=("asr","discard-mismatch"),default="asr")
    parser.add_argument("--cache-tutor-tts",action=argparse.BooleanOptionalAction,default=False,
                        help="Reuse validated identical tutor WAV in this synthetic run only")
    parser.add_argument("--diagnostic-continue",action="store_true",help="PCM only: continue past delivered imitation models without verified voice; never count as strict pass")
    parser.add_argument("--listen",action="store_true",help="Play saved tutor WAV in PCM mode; otherwise fast playback acknowledgement")
    parser.add_argument("--prepare-only",action="store_true",help="Generate stress WAVs only; no learner DB or cloud calls")
    parser.add_argument("--allow-live",action="store_true",help="Explicit permission for bounded DeepSeek calls on synthetic data")
    resume_group=parser.add_mutually_exclusive_group()
    resume_group.add_argument("--resume-from",type=Path,help="Copy and continue a stopped synthetic PCM run; retain prior coverage and charge against total limits")
    resume_group.add_argument("--resume-archive",type=Path,help="Find the matching original local run using its exported ZIP")
    parser.add_argument("--recover",type=Path,help="Rebuild summary from existing durable logs without starting models")
    a=parser.parse_args()
    if a.recover:
        directory=run_directory(a.recover)
        result=read_report(directory)
        sync_json(directory/"summary.json",result)
        print(json.dumps({k:v for k,v in result.items() if k not in ("completed_step_events","review_candidates")},ensure_ascii=False,indent=2))
        return 0
    if a.diagnostic_continue and (a.mode!="pcm" or a.prepare_only):parser.error("Diagnostic continuation requires real PCM mode")
    if (a.resume_from or a.resume_archive) and (a.prepare_only or a.mode!="pcm" or not a.require_full_route):parser.error("Resume needs a live full PCM acceptance run")
    if not a.prepare_only and not a.allow_live:parser.error("Use --prepare-only or explicitly --allow-live")
    try:
        budget=Decimal(a.budget)
        if not budget.is_finite() or not Decimal("0.001")<=budget<=Decimal("5"):raise ValueError()
        if not 0<=a.pause_every<=2000 or not 0<=a.seed<2**31 or not 1<=a.sessions<=150 or not 1<=a.max_turns<=2000 or not 1<=a.max_minutes<=600 or not 10<=a.idle_timeout<=600 or not 3*a.sessions<=a.max_requests<=3000:raise ValueError()
        per_budget=(budget/a.sessions).quantize(Decimal("0.000001"),rounding="ROUND_DOWN")
        if per_budget<Decimal(".001"):raise ValueError()
    except (ValueError,InvalidOperation):parser.error("Invalid time, turn, session, request or estimated budget limits")
    a.voice_root=a.voice_root.resolve()
    if a.archive is not None:
        try:a.archive=resolve_report_path(a.archive)
        except ValueError as exc:parser.error(str(exc))
        if a.archive.exists():parser.error("Файл отчёта уже существует")
    if not a.prepare_only and not (a.voice_root/".venv/bin/python").is_file():parser.error("Voice environment unavailable")
    if sys.platform!="darwin":parser.error("Audio generation and playback require macOS")
    a.output_root=a.output_root.expanduser().resolve()
    if a.output_root.is_relative_to(ROOT):parser.error("Store synthetic audio outside the repository")
    a.output_root.mkdir(parents=True,exist_ok=True)
    if a.resume_archive:
        from voice_beta_resume import locate_resume_archive
        try:a.resume_from=locate_resume_archive(a.resume_archive,a.output_root)
        except (OSError,ValueError) as exc:parser.error(str(exc))
    directory=a.output_root/(time.strftime("%Y%m%d-%H%M%S")+"-"+secrets.token_hex(3))
    directory.mkdir(mode=0o700)
    for name in ("audio","spool","cache"):(directory/name).mkdir(mode=0o700)
    sync_bytes(directory/MARKER,b"synthetic-only\n")
    try:commit=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True,timeout=5).strip()
    except (OSError,subprocess.SubprocessError):commit="unknown"
    try:voice_commit=subprocess.check_output(["git","rev-parse","HEAD"],cwd=a.voice_root,text=True,timeout=5).strip()
    except (OSError,subprocess.SubprocessError):voice_commit="unknown"
    manifest={"commit":commit,"voice_commit":voice_commit,"voice_root":str(a.voice_root),"python":sys.version.split()[0],"mode":a.mode,"scenario":a.scenario,"seed":a.seed,
              "budget_usd_estimate":str(budget),"allocated_per_session":str(per_budget),
              "max_requests":a.max_requests,"max_turns":a.max_turns,"max_minutes":a.max_minutes,
              "sessions":a.sessions,"asr_policy":a.asr_policy,"prepare_only":a.prepare_only,"pause_every":a.pause_every,
              "tts_backend":a.tts_backend,"vox_voice":a.vox_voice,"require_full_route":a.require_full_route,
              "cache_tutor_tts":a.cache_tutor_tts,"diagnostic_continue":a.diagnostic_continue}
    sync_json(directory/"manifest.json",manifest)
    print("REPORT:",directory,flush=True)
    print("Stop: Ctrl+C or touch "+str(directory/"STOP"),flush=True)
    key=None
    if not a.prepare_only:
        from course.provider_selection import read_deepseek_key
        key=read_deepseek_key(a.config_root.resolve()/".env")
    run=Run(a,directory,key)
    signal.signal(signal.SIGINT,lambda *_:run.request_stop("ctrl_c"))
    signal.signal(signal.SIGTERM,lambda *_:run.request_stop("sigterm"))
    status="error"
    try:
        from voice_beta_audio import MacStudentVoice,CONDITIONS,metrics
        from voice_beta_student import Student,load_custom
        voice=MacStudentVoice(directory/"cache",run.utility,a.voice_en,a.voice_ru)
        manifest.update(voice_en=voice.english,voice_ru=voice.russian)
        sync_json(directory/"manifest.json",manifest)
        if a.prepare_only:
            for i,condition in enumerate(CONDITIONS):
                pcm=voice.render("I'm twenty years old." if condition not in ("silence","noise_only") else "",condition,a.seed+i)
                file=directory/"audio"/("preview-"+condition+".wav")
                sync_bytes(file,wav_bytes(pcm))
                run.actions.write("preview",condition=condition,file=file.name,**metrics(pcm))
            status="prepared_no_live_test"
        else:
            if not key:raise ValueError("DeepSeek key is missing")
            steps=inventory()
            from voice_beta_student import DIALOGUES
            missing=[sid for sid,step in steps.items() if step["kind"]=="conversation"
                     and (not step.get("cues") or len(DIALOGUES.get(sid,[]))!=len(step["cues"]))]
            if missing:raise ValueError("Missing A0 dialogue fixtures: "+", ".join(missing))
            manifest["expected_guided_steps"]=list(steps)
            first_session=1
            request_limit=a.max_requests//a.sessions
            if a.resume_from:
                from voice_beta_resume import plan_resume,copy_resume
                source=run_directory(a.resume_from)
                previous_report=read_report(source)
                resume=plan_resume(source,ROOT,manifest,steps,previous_report)
                copy_resume(source,directory,resume)
                manifest["resume"]=resume
                first_session=resume["source_session"]+1
                run.turn=resume["source_turn"]
                per_budget=(Decimal(resume["remaining_budget"])/resume["remaining_sessions"]).quantize(Decimal("0.000001"),rounding="ROUND_DOWN")
                request_limit=resume["remaining_requests"]//resume["remaining_sessions"]
                manifest["allocated_per_session"]=str(per_budget)
                run.actions.write("resumed",**resume)
                print("RESUMED:",resume["prior_accounted"],"accounted steps; next session",first_session,flush=True)
            sync_json(directory/"manifest.json",manifest)
            custom=load_custom(a.script,steps)
            if custom:sync_json(directory/"custom-probes.json",custom)
            student=Student(steps,a.scenario,custom,a.seed,diagnostic_continue=a.diagnostic_continue)
            for i in range(first_session,a.sessions+1):
                run.check()
                run.session=i
                student.reset_session()
                print(f"Session {i}/{a.sessions}; synthetic turns {run.turn}/{a.max_turns}",flush=True)
                reason=run.session_run(student,voice,per_budget,request_limit)
                if reason=="guided_route_complete" and run.final_route:
                    status="route_complete"
                    break
                if reason=="guided_route_complete":
                    # The next session may select a new phase. Continue only
                    # within explicit user limits, never invent completion.
                    status="phase_complete"
                elif reason=="guided_lesson_complete":status="lesson_complete"
                else:
                    status=reason or "worker_stopped_or_pending"
                    break
            else:status="session_limit"
    except StopRun as exc:
        status=str(exc)
    except KeyboardInterrupt:
        status="ctrl_c"
    except Exception as exc:
        run.actions.write("driver_error",error_type=type(exc).__name__,message=str(exc)[:500])
        print("Driver error:",type(exc).__name__,run.actions.redact(str(exc)[:300]),file=sys.stderr)
        status="error"
    finally:
        run.actions.write("run_end",status=status)
        report=None
        try:
            report=read_report(directory)
            sync_json(directory/"summary.json",report)
            print("Route coverage:",json.dumps(report["route_coverage"],ensure_ascii=False),flush=True)
        except Exception as exc:
            print("Summary incomplete; use --recover:",type(exc).__name__,file=sys.stderr)
        if a.archive is not None:
            try:
                import zipfile
                a.archive.parent.mkdir(parents=True,exist_ok=True)
                with zipfile.ZipFile(a.archive,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=3) as archive:
                    for file in sorted(directory.glob("*.json"))+sorted(directory.glob("*.jsonl"))+sorted((directory/"audio").glob("*.wav")):
                        archive.write(file,file.relative_to(directory))
                print("ARCHIVE:",a.archive,flush=True)
                if not a.no_diagnostic_export:
                    from voice_beta_export import export_diagnostic
                    compact=a.archive.with_name(a.archive.stem+"-diagnostic.zip")
                    export_diagnostic(directory,compact)
                    print("DIAGNOSTIC ARCHIVE:",compact,flush=True)
            except Exception as exc:
                print("Archive failed:",type(exc).__name__,file=sys.stderr)
                status="error"
        print("Saved:",directory,flush=True)
    if a.require_full_route and not (report and report["route_coverage"]["strict_route_passed"] and status=="route_complete"):
        return 2
    return 1 if status=="error" or report is None else 0

if __name__=="__main__":
    raise SystemExit(main())
