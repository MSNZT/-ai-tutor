#!/usr/bin/env python3
"""Replay the preserved physical-beta evidence offline. No learner DB writes,
no HTTP, no live mic or playback. Optional real Whisper and pinned HuBERT.
"""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import time
import wave
from types import SimpleNamespace
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from course_voice_io import enable_voice_checkout,VoiceBranchIO
from voice_beta_journal import Journal,read_rows,sync_json
from course.provider_context import estimate_structured,pack_structured
from course.guided_tutor import SYSTEM,SCHEMA,SUPPORT_SYSTEM
from course.desktop_lesson import tutor_voice_style
from course.guided_self_repair import retracted_act_conflict
from course.short_transcript import short_english_candidate

def read_wav(path):
    import numpy as np
    with wave.open(str(path),"rb") as w:
        if (w.getnchannels(),w.getsampwidth(),w.getframerate())!=(1,2,16000):
            raise ValueError("Unexpected baseline WAV format")
        pcm=w.readframes(w.getnframes())
    return np.frombuffer(pcm,dtype="<i2").astype(np.float32)/np.float32(32768)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--voice-root",type=Path,required=True)
    p.add_argument("--baseline",type=Path,required=True,help="Existing physical run directory, not parent audit folder")
    p.add_argument("--output",type=Path,required=True,help="New directory for independent replay")
    p.add_argument("--asr",action="store_true",help="Replay every captured WAV through real local Whisper")
    p.add_argument("--acoustic",action="store_true",help="Run real pinned HuBERT on reviewed exact examples")
    a=p.parse_args()
    base=a.baseline.resolve(strict=True)
    if not (base/"manifest.json").is_file() or not (base/"audio").is_dir():
        p.error("Expected saved voice-beta run")
    out=a.output.expanduser().resolve()
    if out==base or out.is_relative_to(base) or out.is_relative_to(ROOT):
        p.error("Keep replay reports separate from original run and repo")
    out.mkdir(parents=True,exist_ok=False)
    os.environ.update(HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1")
    voice=enable_voice_checkout(a.voice_root)
    from ai_tutor.config import Config
    from ai_tutor.inference.deepseek import DeepSeek
    config=Config()
    def no_http(*args,**kwargs):
        raise AssertionError("Offline replay must not contact DeepSeek")
    provider=DeepSeek(config,api_key="offline-analysis-key",opener=no_http)
    journal=Journal(out/"replay.jsonl")
    status="error"
    try:
        # Same system/style/schema preparation as the real pinned adapter.
        # Also stress each archived request with long optional history.
        for log in sorted(base.glob("provider-*.jsonl")):
            for row in read_rows(log):
                if row.get("kind")!="request":continue
                payload=json.loads(row["user"])
                schema=row["schema"]
                if "learner" in payload and "alternative_may_complete" in payload:
                    system=SYSTEM
                elif "question" in payload and "replay_available" in payload:
                    system=SUPPORT_SYSTEM
                else:
                    journal.write("context_uncovered",call=row.get("call"),task=row.get("task"))
                    continue
                system+="\n"+tutor_voice_style("male")
                for stressed in (False,True):
                    user=row["user"]
                    if stressed:
                        varied=dict(payload,recent_dialogue=[
                            {"role":"learner" if i%2==0 else "tutor",
                             "text":str(i)+" русская реплика с пояснением "*25} for i in range(8)])
                        user=json.dumps(varied,ensure_ascii=False)
                    original=json.loads(user)
                    packed,meta=pack_structured(system,user,schema,config.context_tokens)
                    final=json.loads(packed)
                    suffix="\nReturn only a JSON object, without Markdown."
                    suffix+="\nJSON schema: "+json.dumps(schema,ensure_ascii=False,separators=(",",":"))
                    provider._messages(system+suffix,[],packed)
                    assert provider.last_prompt_tokens==estimate_structured(system,packed,schema)
                    assert meta["after"]<=config.context_tokens
                    for k in set(original)-{"recent_dialogue","recent_completed","prior_learning"}:
                        assert final[k]==original[k],k
                    journal.write("context_ok",call=row.get("call"),task=row.get("task"),
                                  stressed=stressed,**meta)
        assert provider.requests==0
        assert any(r["kind"]=="context_ok" for r in read_rows(out/"replay.jsonl")), "No supported archived requests replayed"
        # The exact observed retraction plus the opposite direction. These
        # deterministic checks do not replace the live semantic regression.
        step={"kind":"respond","accept":["hello","hi"]}
        for text,expected in (("Hello, no, I mean goodbye.","greeting"),
                              ("Goodbye, no, I mean hello.",None),
                              ("Hello, I mean hi.",None)):
            actual=retracted_act_conflict(step,text)
            assert actual==expected
            journal.write("self_repair_ok",text=text,conflict=actual)
        if a.asr or a.acoustic:
            from ai_tutor.inference.stt import SpeechToText
            from ai_tutor.inference.pronunciation import Pronunciation,model_path
            from course.lesson_planner import LessonPlan
            from course.reader import CoursePackage
            from course.learning import PracticeCourse
            plan=LessonPlan(PracticeCourse(CoursePackage(ROOT/"course",allow_draft=True)))
            stt=SpeechToText() if a.asr else None
            engine=Pronunciation(model_path(config.db)) if a.acoustic else None
            if engine is not None and not engine.path.is_file():
                raise FileNotFoundError("Pinned acoustic model is not installed")
            shell=SimpleNamespace(io=SimpleNamespace(pronunciation=engine),
                                  measure=lambda stage,operation:operation())
            # Original baseline was single-session greetings only. We use
            # the recorded task ID, not file name or expected transcript,
            # to select the same authored short-speech policy.
            for log in sorted(base.glob("capture-*.jsonl")):
                session=int(log.stem.rsplit("-",1)[1])
                action_rows=read_rows(base/"actions.jsonl")
                original_asr=[r for r in action_rows if r.get("kind")=="asr" and r.get("session")==session]
                delivered=[r for r in action_rows if r.get("kind")=="audio_delivered" and r.get("session")==session]
                captures=[r for r in read_rows(log) if r.get("kind")=="capture"]
                if len(delivered)!=len(captures):
                    raise ValueError("Cannot safely pair this run's captures and student probes")
                for i,row in enumerate(captures):
                    name=row.get("file")
                    if not isinstance(name,str) or not re.fullmatch(r"captured-\d{3}-\d{5}\.wav",name):
                        continue
                    file=base/"audio"/name
                    if file.is_symlink():raise ValueError("Unexpected WAV symlink")
                    sid=(row.get("task") or "").removeprefix("task.guided.")
                    if sid not in plan.steps:continue
                    step=plan.steps[sid][1]
                    original=next((x for x in original_asr if x.get("turn")==delivered[i]["turn"]),None)
                    actual=original.get("recognized","") if original else ""
                    if stt is not None:
                        raw=read_wav(file)
                        started=time.monotonic()
                        result=stt.recognize(raw,"en")
                        short=step["kind"]=="conversation" or step["kind"]!="personal" and any(len(x.split())==1 for x in step["accept"])
                        if short:result=short_english_candidate(stt,raw,result,lambda _,fn:fn())
                        text=result.text.strip() if result is not None else ""
                        journal.write("asr_replay",task=sid,file=name,original=actual,
                                      recognized=text,seconds=round(time.monotonic()-started,3))
                    if engine is not None and step["kind"]=="model" and plan.matches(step,actual):
                        started=time.monotonic()
                        result=VoiceBranchIO.assess_guided_pronunciation(shell,step["cue"],
                                 {"wav":file.read_bytes(),"confirmed":True,"transcript_reviewed":True})
                        journal.write("acoustic_replay",task=sid,file=name,
                                      status=result.status if result else "unsupported",
                                      observed=list(result.observed) if result else [],
                                      seconds=round(time.monotonic()-started,3))
                        assert result is not None and result.status!="unavailable",name
        replayed=read_rows(out/"replay.jsonl")
        if a.asr:assert any(r["kind"]=="asr_replay" for r in replayed), "No ASR audio replayed"
        if a.acoustic:assert any(r["kind"]=="acoustic_replay" for r in replayed), "No eligible reviewed model audio replayed"
        status="completed"
    except KeyboardInterrupt:
        status="interrupted"
    except Exception as exc:
        journal.write("error",error_type=type(exc).__name__,message=str(exc)[:400])
        raise
    finally:
        rows=read_rows(out/"replay.jsonl")
        summary={"status":status,"baseline":base.name,"context_checks":sum(r["kind"]=="context_ok" for r in rows),
                 "self_repair_checks":sum(r["kind"]=="self_repair_ok" for r in rows),
                 "asr_replays":sum(r["kind"]=="asr_replay" for r in rows),
                 "acoustic_replays":sum(r["kind"]=="acoustic_replay" for r in rows),
                 "http_requests":provider.requests,"live_mic":False,
                 "limitations":"No claim of pronunciation accuracy, live UX or pedagogical validity."}
        sync_json(out/"summary.json",summary)
        print(json.dumps(summary,ensure_ascii=False,indent=2),flush=True)
    return 0 if status=="completed" else 1

if __name__=="__main__":
    raise SystemExit(main())
