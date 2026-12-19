#!/usr/bin/env python3
"""Offline full-stack smoke: real Vox worker, pinned Whisper and HuBERT.

No DeepSeek/API request, learner DB, microphone or course progress mutation.
Synthetic speech tests compatibility, not ASR accuracy or human pronunciation.
Optional --live runs real playback via the same adapter used by the desktop.
"""
import argparse
from dataclasses import replace
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback
import wave

ROOT=Path(__file__).resolve().parents[1]
OUT=Path.home()/"ai-tutor-validation"/"course-vox-stack"
sys.path.insert(0,str(ROOT))

def checkpoint(path,data):
    temp=path.with_suffix(".tmp")
    temp.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    temp.replace(path)

def rss(pid):
    try:
        return int(subprocess.check_output(["/bin/ps","-o","rss=","-p",str(pid)],
                                            text=True,timeout=3).strip())*1024
    except (ValueError,OSError,subprocess.SubprocessError):return None

def host_memory():
    try:return subprocess.check_output(["/usr/bin/vm_stat"],text=True,timeout=4)
    except (OSError,subprocess.SubprocessError):return None

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--voice-root",type=Path,default=Path(os.environ.get("AI_TUTOR_VOICE_ROOT",str(ROOT))))
    p.add_argument("--output",type=Path,default=OUT)
    p.add_argument("--turns",type=int,default=12)
    p.add_argument("--live",action="store_true")
    a=p.parse_args()
    if not 4<=a.turns<=40:p.error("turns must be 4..40")
    base=a.output.expanduser().resolve()
    if base.is_relative_to(ROOT) or base.is_relative_to(a.voice_root.resolve()):
        p.error("Report must be outside both checkouts")
    base=base/time.strftime("%Y%m%d-%H%M%S")
    base.mkdir(parents=True,exist_ok=False)
    report={"status":"loading","rows":[],"live":a.live,"expected_turns":a.turns,
            "network_provider_calls":0,"synthetic_audio":True,"vm_stat_before":host_memory()}
    def save():checkpoint(base/"metrics.json",report)
    save()
    branch=None
    try:
        os.environ["HF_HUB_OFFLINE"]="1"
        os.environ["TRANSFORMERS_OFFLINE"]="1"
        from course_voice_io import enable_voice_checkout,VoiceBranchIO
        enable_voice_checkout(a.voice_root)
        import numpy as np
        import mlx.core as mx
        from ai_tutor.config import Config
        from ai_tutor.audio.processing import resample,pcm16
        from ai_tutor.audio import interruption
        from course_vox_runtime import VOICES
        from course.guided_acoustics import supports
        # The real Config.db only resolves the model asset path; the voice
        # adapter neither opens learner storage nor writes any database.
        config=replace(Config(),provider="deepseek",tts_backend="supertonic",
                       tts_voice="M1",stt_backend="whisper")
        branch=VoiceBranchIO(config,tts_backend="voxcpm2",speed=1.,write=lambda s:print(s,flush=True),
                             tts_notice=lambda s:print(s,flush=True))
        client=branch.vox.client
        started=time.perf_counter()
        ready=client.start()
        report["worker_ready"]=ready
        report["cold_start_s"]=time.perf_counter()-started
        def snapshot():
            return {"parent_rss_bytes":rss(os.getpid()),
                    "worker_rss_bytes":rss(client.proc.pid) if client.proc else None,
                    "parent_mlx":branch.io.memory()}
        report["before_stt"]=snapshot()
        report["status"]="running";save()
        # Alternate voices and exact authored pronunciation targets. Reuse
        # the same live worker as Whisper loads/retains its own MLX weights.
        targets=("Hello!","Thank you!","I read.","Ship, sheep.","Bye!","Think, this.")
        for i in range(a.turns):
            voice=VOICES[i%2];target=targets[(i//2)%len(targets)]
            assert supports(target)
            arrays=[]
            interruption.begin()
            try:
                meta=client.synthesize(target,voice,lambda pcm,rate:arrays.append(pcm.copy()))
            finally:interruption.end()
            pcm=np.concatenate(arrays)
            if len(pcm)!=meta["frames"]:raise RuntimeError("PCM frame count mismatch")
            row={"index":i,"voice":voice,"target":target,"tts":meta,"after_tts":snapshot()}
            audio=np.ascontiguousarray(resample(pcm,meta["rate"],16000),dtype=np.float32)
            start=time.perf_counter()
            result=branch.io.stt.recognize(audio,"en")
            row["stt_s"]=time.perf_counter()-start
            row["stt_text"]=result.text if result else None
            row["stt_language"]=result.language if result else None
            row["after_stt"]=snapshot()
            out=io.BytesIO()
            with wave.open(out,"wb") as w:
                w.setnchannels(1);w.setsampwidth(2);w.setframerate(16000)
                w.writeframes(pcm16(audio).tobytes())
            start=time.perf_counter()
            acoustic=branch.assess_guided_pronunciation(target,{"wav":out.getvalue(),"text":target,
                "confirmed":True,"transcript_reviewed":True})
            row["acoustic_s"]=time.perf_counter()-start
            row["acoustic_status"]=getattr(acoustic,"status",None)
            row["acoustic_model_failed"]=branch.io.pronunciation.failed
            row["after_hubert"]=snapshot()
            report["rows"].append(row);save()
            print(f"{i+1}/{a.turns} {voice} {target}: STT={row['stt_text']!r} HuBERT={row['acoustic_status']} first={meta['first_received_s']:.3f}s",flush=True)
            if row["acoustic_model_failed"] or row["acoustic_status"] in (None,"unavailable","unsupported"):
                raise RuntimeError("HuBERT path unavailable")
        if not all(any(r["voice"]==v and r["stt_text"] for r in report["rows"]) for v in VOICES):
            raise RuntimeError("Whisper returned no usable transcript for at least one voice")
        # Actual worker cancellation while a long utterance is producing PCM.
        old=client.proc
        before=time.perf_counter()
        interruption.begin()
        try:
            def cancel_on_pcm(pcm,rate):
                interruption.request()
                interruption.check()
            try:
                client.synthesize("Сегодня мы продолжим урок. "+("Listen carefully and repeat. "*8),
                                  "daniel-friendly",cancel_on_pcm)
            except interruption.AudioInterrupted:
                pass
            else:
                raise RuntimeError("Cancellation not observed")
        finally:interruption.end()
        if client.proc is not None or old.poll() is None:
            raise RuntimeError("Cancelled worker still running")
        report["cancel"]={"cleanup_s":time.perf_counter()-before,"old_pid":old.pid}
        save()
        resumed=client.synthesize("Nice to meet you!","puck",lambda *_:None)
        report["cancel"].update(resumed=True,new_pid=client.proc.pid,resumed_turn=resumed)
        save()
        if a.live:
            live=[]
            for voice in VOICES:
                branch.vox.voice=voice
                interruption.begin()
                try:
                    branch.speak("Отлично! Теперь скажи: Nice to meet you. Как твоё самочувствие сегодня?")
                finally:interruption.end()
                row=dict(branch.vox.last_metrics,voice=voice)
                live.append(row)
                report["playback"]=live;save()
                if branch.vox.disabled or row.get("device_mode")!="incremental":
                    raise RuntimeError("Vox fallback or wrong playback mode")
                device=row["device"]
                if device["device_underflows"] or device["starvation_s"]>0:
                    raise RuntimeError("Device starvation")
        report["status"]="ok"
        # STT errors/uncertainty are reported, not converted into fictitious
        # phoneme or learner success. This is a compatibility gate.
        report["stt_nonempty"]=sum(bool(r["stt_text"]) for r in report["rows"])
        report["acoustic_status_counts"]={s:sum(r["acoustic_status"]==s for r in report["rows"])
                                            for s in ("match","cue","uncertain")}
        report["after_all"]=snapshot()
    except Exception as exc:
        traceback.print_exc()
        report.update(status="error",error_type=type(exc).__name__,error=str(exc))
    finally:
        if branch is not None:
            try:branch.close()
            except Exception as exc:report.update(status="error",cleanup_error=type(exc).__name__)
        report["vm_stat_after"]=host_memory()
        save()
    print("Saved:",base,report["status"],flush=True)
    return int(report["status"]!="ok")
if __name__=="__main__":
    raise SystemExit(main())
