#!/usr/bin/env python3
"""Validate the approved patch-4/patch-8 latent stream on a real audio device
and under repeated use. No tutor/learner changes or new weights.

The original full VAE decode is retained as a per-turn numerical oracle.
The playback path only receives incremental PCM, never the oracle waveform.
"""
import argparse
import hashlib
import inspect
import json
from pathlib import Path
import statistics
import subprocess
import sys
import time

from voxcpm2_benchmark import ROOT, OUT, refs, setup, save, reference_hash
from voxcpm2_voice_catalog import synth
from voxcpm2_native_stream_probe import Probe, APPROVED_GENERATE_SHA, APPROVED_REFS
from voxcpm2_whole_quality import CASES, VOICES, STYLES_BY_VOICE
from voxcpm2_optimize import install_compile
from voxcpm2_runtime_validation import Playback, install_two_refs, atomic_json, memory

LIVE_LABELS=("short-ru","short-en","short-mixed","ending","03-mixed")
SOAK_CASES={**CASES,
    "es":"Привет! Послушай: Hola, ¿cómo estás? Muy bien, gracias. ¿Y tú?",
    "short-word":"Hello!",
    "short-grammar":"I'm means I am. Например: I'm happy.",
}
GAIN=.8

class DrainPlayback(Playback):
    """Separate end-of-stream enqueue from wait, so the oracle can't delay it."""
    def seal(self):
        import numpy as np
        if not self.started_stream: raise RuntimeError("No audio queued")
        self.tail_frames=round(self.rate*.25)
        self.q.put(np.zeros(self.tail_frames,dtype=np.float32))
        self.q.put(self.END)

    def await_drain(self, timeout):
        if not self.finished.wait(timeout):
            raise TimeoutError("Audio playback did not finish")
        self.stream.stop()
        self.completed=True
        return {"first_dac_s":self.first_dac_s,
                "last_dac_including_padding_s":self.last_dac_s,
                "starvation_s":self.starved_frames/self.rate,
                "device_underflows":self.underflows,
                "output_frames":self.output_frames-self.tail_frames,
                "device_tail_frames":self.tail_frames,
                "device_latency_s":float(self.stream.latency)}

class LiveProbe(Probe):
    def __init__(self,mx,model,group,audible):
        super().__init__(mx,model,group)
        self.audible=audible
        self.player=None
        self.sent=0
        self.sent_frames=0
        self.sealed=False

    def dispatch(self):
        if not self.audible: return
        import numpy as np
        while self.sent<len(self.audio):
            x=self.audio[self.sent]
            if self.player is None: self.player=DrainPlayback(self.rate,self.started)
            # Fixed gain, not per-window loudness normalization.
            # No fade, trim, resampling, or crossfade on generated speech.
            pcm=np.ascontiguousarray(x*GAIN,dtype=np.float32)
            if np.max(np.abs(pcm))>1: raise ValueError("Clipping at fixed gain")
            self.player.put(pcm)
            self.sent+=1
            self.sent_frames+=len(pcm)

    def flush(self):
        super().flush()
        self.dispatch()

    def full_decode(self,z,*args,**kwargs):
        # Base method flushes final partial group, appends the single VAE tail,
        # verifies latents and creates the oracle decode. It does not play it.
        result=super().full_decode(z,*args,**kwargs)
        self.dispatch()
        if self.player:
            self.player.seal()
            self.sealed=True
        return result

    def close_output(self):
        if self.player: self.player.close()

def percentile(x,p):
    import math
    v=sorted(x)
    return v[max(0,math.ceil(p*len(v))-1)] if v else None

def summary(rows):
    s={"turns":len(rows),"numerical_passes":sum(r["stream"]["numerical_ok"] for r in rows),
       "sample_count_passes":sum(r["stream"]["sample_count_match"] for r in rows)}
    for k in ("first_ready_s","stream_rtf","max_abs_delta","tail_max_delta","estimated_gap_s"):
        v=[r["stream"][k] for r in rows]
        if v:s[k]={"median":statistics.median(v),"p95":percentile(v,.95),"max":max(v)}
    device=[r["device"] for r in rows if "device" in r]
    if device:
        v=[r["first_dac_s"] for r in device if r["first_dac_s"] is not None]
        s["first_dac_s"]={"median":statistics.median(v),"p95":percentile(v,.95),"max":max(v)} if v else None
        s["starvation_s_total"]=sum(r["starvation_s"] for r in device)
        s["device_underflows_total"]=sum(r["device_underflows"] for r in device)
    for k in ("active_bytes","cache_bytes","peak_bytes","rss_peak_bytes"):
        v=[r["memory"][k] for r in rows if k in r.get("memory",{})]
        if v: s[k]={"first":v[0],"last":v[-1],"max":max(v)}
    return s

def run_turn(mx,model,ref,voice,text,seed,group,audible):
    probe=LiveProbe(mx,model,group,audible)
    probe.attach()
    try:
        full,rate,metrics=synth(mx,model,text,seed,7,reference=ref,instruction=STYLES_BY_VOICE[voice])
        if rate!=probe.rate: raise RuntimeError("Sample rate mismatch")
        emitted,stream=probe.compare(full)
        row={"voice":voice,"seed":seed,"text":text,"generation":metrics,
             "stream":stream,"memory":memory(mx),
             "full_sha256":hashlib.sha256(full.tobytes()).hexdigest()}
        if audible:
            if not probe.sealed or probe.player is None:
                raise RuntimeError("Audio stream not sealed")
            device=probe.player.await_drain(len(emitted)/rate+15)
            if device["output_frames"]!=len(emitted) or probe.sent_frames!=len(emitted):
                raise RuntimeError("Playback lost or duplicated samples")
            row["device"]=device
        return emitted,full,rate,row
    finally:
        probe.detach()
        probe.close_output()

def worker(a):
    directory=a.output
    stats={"encoder_calls":0,"hits":0,"misses":0,"encode_s":0.,"compiled_calls":0}
    refs_map={"puck":a.puck,"daniel-friendly":a.daniel}
    report={"status":"loading","mode":a.mode,"group":a.group,"rows":[],"stats":stats,
            "steps":7,"cfg":2.0,"playback_gain":GAIN,
            "voices":{v:{"path":str(p),"sha256":reference_hash(p),
                         "instruction":STYLES_BY_VOICE[v]} for v,p in refs_map.items()}}
    def checkpoint():
        report["summary"]=summary(report["rows"])
        atomic_json(directory/"metrics.json",report)
    checkpoint()
    try:
        mx,model,meta=setup("4bit")
        report["metadata"]=meta
        if hashlib.sha256(inspect.getsource(model.generate).encode()).hexdigest()!=APPROVED_GENERATE_SHA:
            raise RuntimeError("Installed generate() changed; validate before use")
        if getattr(model.audio_vae.config,"use_noise_block",None) is not False:
            raise RuntimeError("Unexpected stochastic or unknown VAE")
        for v,p in refs_map.items():
            if reference_hash(p)!=APPROVED_REFS[v]: raise RuntimeError(f"{v}: reference changed")
        install_two_refs(mx,model,refs_map,stats)
        report["compile_status"]=install_compile(mx,model,stats)
        report["status"]="warming"
        checkpoint()
        for v in VOICES:
            synth(mx,model,"Hello, let's begin.",42,7,reference=refs_map[v],instruction=STYLES_BY_VOICE[v])
        if not stats["compiled_calls"]: raise RuntimeError("Compilation not exercised")
        for v in VOICES:
            _,_,_,row=run_turn(mx,model,refs_map[v],v,"Hello, let's begin.",42,a.group,False)
            if not row["stream"]["numerical_ok"]: raise RuntimeError("Warmup numerical mismatch")
            report.setdefault("warmup",{})[v]=row
            checkpoint()
        if hasattr(mx,"reset_peak_memory"): mx.reset_peak_memory()
        if a.mode=="live":
            schedule=[(v,label,42) for label in LIVE_LABELS for v in VOICES]
        else:
            labels=list(SOAK_CASES)
            schedule=[(VOICES[i%2],labels[(i//2)%len(labels)],42+i//(2*len(labels))) for i in range(a.turns)]
        report["expected_turns"]=len(schedule)
        report["status"]="running"
        checkpoint()
        for i,(v,label,seed) in enumerate(schedule):
            print(f"{a.mode} {i+1}/{len(schedule)} {v} {label}",flush=True)
            emitted,full,rate,row=run_turn(mx,model,refs_map[v],v,SOAK_CASES[label],seed,a.group,a.mode=="live")
            row.update(label=label,index=i)
            report["rows"].append(row)
            # Preserve live samples, first example per speaker/case, and failures.
            if a.mode=="live" or i<2*len(SOAK_CASES) or not row["stream"]["numerical_ok"]:
                path=directory/v/f"{i:03d}-{label}"
                save(path.with_name(path.name+"-stream.wav"),emitted,rate)
                save(path.with_name(path.name+"-full.wav"),full,rate)
            checkpoint()
            d=row.get("device",{})
            print(f"  first={row['stream']['first_ready_s']:.3f}s RTF={row['stream']['stream_rtf']:.3f}"
                  f" DAC={d.get('first_dac_s')} gap={d.get('starvation_s')}"
                  f" error={row['stream']['max_abs_delta']:.7g}",flush=True)
            if not row["stream"]["numerical_ok"]:
                raise RuntimeError("Numerical mismatch; saved comparison")
        if stats["misses"]!=2 or not stats["hits"]: raise RuntimeError("Reference cache not isolated")
        report["status"]="ok"
        if a.mode=="live" and any(r["device"]["device_underflows"] or r["device"]["starvation_s"]>0 for r in report["rows"]):
            report["status"]="device_gap"
    except Exception as exc:
        import traceback
        traceback.print_exc()
        report.update(status="error",error=str(exc))
    finally: checkpoint()
    print(report["status"],report["summary"],flush=True)
    return int(report["status"]!="ok")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode",choices=("live","soak"))
    p.add_argument("--group",type=int,choices=(4,8),default=4)
    p.add_argument("--turns",type=int,default=100)
    p.add_argument("--daniel",type=Path)
    p.add_argument("--puck",type=Path,default=Path.home()/"ai-tutor-validation/voices/puck.wav")
    p.add_argument("--output",type=Path,default=OUT/"native-stream-validation")
    p.add_argument("--worker",action="store_true",help=argparse.SUPPRESS)
    a=p.parse_args()
    a.output=a.output.expanduser().resolve()
    if a.output.is_relative_to(ROOT): p.error("Output must be outside repository")
    if not 2<=a.turns<=200: p.error("turns must be 2..200")
    a.daniel=a.daniel or refs(ROOT).get("daniel")
    if not a.daniel: p.error("Daniel reference missing")
    a.daniel=a.daniel.expanduser().resolve()
    a.puck=a.puck.expanduser().resolve()
    if not a.daniel.is_file() or not a.puck.is_file():p.error("Both reference WAVs must exist")
    if a.worker:return worker(a)
    if a.mode=="live":
        try: import sounddevice
        except ImportError:p.error("Install sounddevice in benchmark venv")
    base=a.output/a.mode/time.strftime("%Y%m%d-%H%M%S")
    base.mkdir(parents=True,exist_ok=False)
    cmd=[sys.executable,"-u",str(Path(__file__).resolve()),a.mode,"--worker",
         "--group",str(a.group),"--turns",str(a.turns),"--daniel",str(a.daniel),
         "--puck",str(a.puck),"--output",str(base)]
    proc=subprocess.Popen(cmd)
    path=base/"metrics.json"
    stamp=None
    last=time.monotonic()
    status=None
    try:
        while proc.poll() is None:
            if path.exists():
                m=path.stat().st_mtime_ns
                if m!=stamp: stamp=m;last=time.monotonic()
            budget=180 if stamp is None else 90
            if path.exists() and json.loads(path.read_text()).get("status")=="loading": budget=180
            if time.monotonic()-last>budget:
                proc.kill();proc.wait();status="timeout";break
            time.sleep(.5)
    finally:
        if proc.poll() is None:proc.kill();proc.wait()
    report=json.loads(path.read_text()) if path.exists() else {}
    status=status or report.get("status",f"exit_{proc.returncode}")
    if proc.returncode and status=="ok":status=f"exit_{proc.returncode}"
    atomic_json(base/"outcome.json",{"status":status,"returncode":proc.returncode})
    print("Saved:",base,status,flush=True)
    return int(status!="ok")
if __name__=="__main__":
    raise SystemExit(main())
