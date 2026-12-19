#!/usr/bin/env python3
"""VoxCPM2 runtime validation, isolated from the tutor.

matrix: compare cache limits, compilation and segmentation on both speakers.
playback: actual PortAudio output, synthesis overlaps playback.
soak: repeated alternating speakers in one resident model, no audio output.
No learner data, LLM or microphone. All reports stay outside the repository.
"""
import argparse
from collections import OrderedDict
import inspect
import json
import math
from pathlib import Path
import queue
import resource
import statistics
import subprocess
import sys
import threading
import time

from voxcpm2_benchmark import ROOT, OUT, refs, setup, save, reference_hash
from voxcpm2_voice_catalog import synth
from voxcpm2_daniel_styles import STYLES
from voxcpm2_optimize import TEXTS, install_compile

MIB = 1024**2
PROFILES = {
    "control": (1024, False, "sentences"),
    "whole-control": (1024, False, "whole"),
    "compiled-1024": (1024, True, "sentences"),
    "compiled-512": (512, True, "sentences"),
    "compiled-256": (256, True, "sentences"),
    "adaptive-512": (512, True, "adaptive"),
}
# The Puck optimization run used the same Friendly instruction as Daniel.
# Preserve that tested conditioning, not a newly invented style.
VOICES = ("daniel-friendly", "puck")
CASES = dict(TEXTS, **{
    "short": ["Nice to meet you!"],
    "stress": ["Начнём с того места, где остановились.", "Как твоё самочувствие?",
               "Послушай: ship, sheep, think, this, three, world, comfortable."],
    "es": ["Привет! Послушай: Hola, ¿cómo estás?", "Muy bien, gracias. ¿Y tú?"],
    "question": ["Отлично!", "А теперь попробуй сказать по-английски: I live in Berlin."],
})

def chunks(parts, policy):
    if policy == "whole":
        return [" ".join(parts)]
    if policy == "sentences":
        return list(parts)
    # First meaningful fragment goes immediately. Merge subsequent adjacent
    # sentences only when the combined length stays under a modest limit.
    # Preserve complete words, punctuation and bilingual examples.
    result = [parts[0]]
    pending = ""
    for part in parts[1:]:
        joined = (pending + " " + part).strip()
        if pending and len(joined) > 105:
            result.append(pending)
            pending = part
        else:
            pending = joined
    if pending:
        result.append(pending)
    return result

def atomic_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)

def memory(mx):
    result = {"rss_peak_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}
    for key in ("active", "cache", "peak"):
        fn = getattr(mx, "get_" + key + "_memory", None)
        if callable(fn):
            result[key+"_bytes"] = int(fn())
    return result

def install_two_refs(mx, model, references, stats):
    original = getattr(model, "_encode_wav", None)
    if not callable(original):
        raise RuntimeError("Reference encoder unavailable")
    sig = inspect.signature(original)
    allowed = {p.resolve() for p in references.values()}
    cached = OrderedDict()
    def wrapped(*args, **kwargs):
        stats["encoder_calls"] += 1
        try:
            bound = sig.bind(*args, **kwargs)
            bound.apply_defaults()
            entries = list(bound.arguments.items())
            first = entries[0][1]
            if not isinstance(first, (str, Path)):
                return original(*args, **kwargs)
            path = Path(first).resolve()
            if path not in allowed or not all(isinstance(v,(str,int,float,bool,type(None))) for _,v in entries[1:]):
                return original(*args, **kwargs)
            st = path.stat()
            key = (str(path),st.st_size,st.st_mtime_ns,tuple(entries[1:]))
        except (TypeError, ValueError, OSError, IndexError):
            return original(*args, **kwargs)
        if key in cached:
            stats["hits"] += 1
            cached.move_to_end(key)
            return cached[key]
        start = time.perf_counter()
        value = original(*args, **kwargs)
        mx.eval(value)
        mx.synchronize()
        cached[key] = value
        stats["misses"] += 1
        stats["encode_s"] += time.perf_counter()-start
        while len(cached)>2:
            cached.popitem(last=False)
        return value
    object.__setattr__(model, "_encode_wav", wrapped)

class Playback:
    """Single output stream per utterance; callback consumes queued samples.

    Callback reports estimated DAC timestamps from PortAudio, not acoustic
    loopback. Initial waiting is separate from starvation after speech begins.
    """
    END = object()
    def __init__(self, rate, started):
        import sounddevice as sd
        self.sd = sd
        self.q = queue.SimpleQueue()
        self.current = None
        self.offset = 0
        self.started = started
        self.first_dac_s = None
        self.last_dac_s = None
        self.starved_frames = 0
        self.underflows = 0
        self.output_frames = 0
        self.rate = rate
        self.finished = threading.Event()
        self.started_stream = False
        self.completed = False
        self.tail_frames = 0
        self.stream = sd.OutputStream(
            samplerate=rate, channels=1, dtype="float32", blocksize=0,
            latency="low", callback=self.callback,
            finished_callback=self.finished.set)

    def callback(self, outdata, frames, timing, status):
        outdata.fill(0)
        if status.output_underflow:
            self.underflows += 1
        # PortAudio and perf_counter use different origins; convert using
        # their local offset within this callback.
        dac = time.perf_counter()-self.started + (timing.outputBufferDacTime-timing.currentTime)
        pos = 0
        while pos < frames:
            if self.current is None:
                try:
                    item = self.q.get_nowait()
                except queue.Empty:
                    if self.first_dac_s is not None:
                        self.starved_frames += frames-pos
                    return
                if item is self.END:
                    raise self.sd.CallbackStop
                self.current = item
                self.offset = 0
            take = min(frames-pos,len(self.current)-self.offset)
            if take:
                if self.first_dac_s is None:
                    self.first_dac_s = dac + pos/self.rate
                outdata[pos:pos+take,0] = self.current[self.offset:self.offset+take]
                self.last_dac_s = dac+(pos+take)/self.rate
                self.output_frames += take
            pos += take
            self.offset += take
            if self.offset == len(self.current):
                self.current = None

    def put(self, audio):
        # Preload real audio before starting the device; do not start an empty
        # callback stream and hope that the producer wins the race.
        self.q.put(audio)
        if not self.started_stream:
            self.stream.start()
            self.started_stream = True

    def finish(self, timeout):
        import numpy as np
        if not self.started_stream:
            raise RuntimeError("No audio queued")
        # Give CoreAudio / Bluetooth / DAC a real silent tail. Never fade or
        # trim generated speech. Keep this padding separate from sample count.
        self.tail_frames = round(self.rate * .25)
        self.q.put(np.zeros(self.tail_frames, dtype=np.float32))
        self.q.put(self.END)
        if not self.finished.wait(timeout):
            raise TimeoutError("Audio playback did not finish")
        # CallbackStop is expected to drain PortAudio. Explicit stop also
        # handles the stream state without aborting queued sound on success.
        self.stream.stop()
        self.completed = True
        return {"first_dac_s":self.first_dac_s,"last_dac_s":self.last_dac_s,
                "starvation_s":self.starved_frames/self.rate,
                "device_underflows":self.underflows,
                "output_frames":self.output_frames-self.tail_frames,
                "device_tail_frames":self.tail_frames,
                "device_latency_s":float(self.stream.latency)}

    def close(self):
        try:
            if self.stream.active:
                if self.completed: self.stream.stop()
                else: self.stream.abort()
        finally:
            self.stream.close()

def validate_audio(audio, rate):
    import numpy as np
    if rate <= 0 or len(audio) == 0 or not np.isfinite(audio).all():
        raise ValueError("Empty or invalid audio")
    peak=float(np.max(np.abs(audio)))
    rms=float(np.sqrt(np.mean(audio.astype(np.float64)**2)))
    if peak < 1e-5 or rms < 1e-6:
        raise ValueError("Nearly silent output")
    return peak,rms

def run_turn(mx, model, ref, parts, seed, policy, audible):
    import numpy as np
    started=time.perf_counter()
    first=None
    player=None
    rate=None
    arrays=[]
    details=[]
    until=0.
    estimated_gap=0.
    try:
        segments=chunks(parts,policy)
        for i,part in enumerate(segments):
            audio,sr,_=synth(mx,model,part,seed,7,reference=ref,instruction=STYLES["friendly"])
            peak,rms=validate_audio(audio,sr)
            if rate is not None and sr!=rate:
                raise ValueError("Sample rate changed during turn")
            rate=sr
            ready=time.perf_counter()-started
            if first is None:
                first=ready
            if i:
                estimated_gap+=max(0.,ready-until)
            until=max(until,ready)+len(audio)/rate
            arrays.append(audio)
            if audible:
                if player is None: player=Playback(rate,started)
                # Same fixed gain for all chunks; no per-sentence pumping.
                player.put(np.clip(audio,-1.,1.).astype(np.float32,copy=False))
            if i+1<len(segments):
                # Queue the boundary silence now, not after the next synthesis.
                # This makes the predicted starvation match the playback queue.
                pause=np.zeros(round(rate*.10),dtype=np.float32)
                arrays.append(pause)
                until+=len(pause)/rate
                if player: player.put(pause)
            details.append({"text":part,"ready_s":ready,"duration_s":len(audio)/rate,
                            "peak":peak,"rms":rms})
        elapsed=time.perf_counter()-started
        merged=np.concatenate(arrays)
        row={"first_ready_s":first,"generation_s":elapsed,
             "duration_s":len(merged)/rate,"rtf":elapsed/(len(merged)/rate),
             "estimated_gap_s":estimated_gap,"fragments":details}
        if player:
            row.update(player.finish(len(merged)/rate+15))
            if row["output_frames"]!=len(merged):
                raise RuntimeError("Audio frame count mismatch")
        row["memory"]=memory(mx)
        return merged,rate,row
    finally:
        if player: player.close()

def percentile(values, p):
    s=sorted(values)
    return s[max(0,math.ceil(p*len(s))-1)] if s else None

def summarize(rows):
    out={}
    for key in ("first_ready_s","first_dac_s","generation_s","rtf","estimated_gap_s","starvation_s"):
        values=[r[key] for r in rows if r.get(key) is not None]
        if values:
            out[key]={"median":statistics.median(values),"p95":percentile(values,.95),"max":max(values)}
    for key in ("active_bytes","cache_bytes","peak_bytes","rss_peak_bytes"):
        values=[r["memory"][key] for r in rows if key in r.get("memory",{})]
        if values:
            out[key]={"first":values[0],"last":values[-1],"max":max(values)}
    out["device_underflows"]=sum(r.get("device_underflows",0) for r in rows)
    out["turns"]=len(rows)
    return out

def worker(a):
    name=a.profile
    limit,compiled,policy=PROFILES[name]
    if a.cache_mib is not None: limit=a.cache_mib
    refs_map={"daniel-friendly":a.daniel,"puck":a.puck}
    directory=a.output/name
    report_path=directory/"metrics.json"
    stats={"encoder_calls":0,"hits":0,"misses":0,"encode_s":0.,"compiled_calls":0}
    report={"status":"loading","profile":name,"cache_mib":limit,"compile":compiled,
            "policy":policy,"steps":7,"cfg":2.0,"style":STYLES["friendly"],
            "voices":{v:{"path":str(p),"sha256":reference_hash(p)} for v,p in refs_map.items()},
            "rows":[],"stats":stats,"mode":a.mode}
    def checkpoint():
        report["summary"]=summarize(report["rows"])
        atomic_json(report_path,report)
    checkpoint()
    try:
        mx,model,meta=setup("4bit")
        mx.set_cache_limit(limit*MIB)
        report["metadata"]=dict(meta, runtime_cache_limit_bytes=limit*MIB)
        report["memory_after_load"]=memory(mx)
        install_two_refs(mx,model,refs_map,stats)
        if compiled: report["compile_status"]=install_compile(mx,model,stats)
        if hasattr(mx,"reset_peak_memory"): mx.reset_peak_memory()
        report["status"]="warming"
        checkpoint()
        for v in VOICES:
            _,_,row=run_turn(mx,model,refs_map[v],["Hello, let's begin."],42,policy,False)
            report.setdefault("warmup",{})[v]=row
            checkpoint()
        if compiled and not stats["compiled_calls"]:
            raise RuntimeError("Compiled estimator was not called")
        if a.mode=="soak":
            # Pair both voices on each case and vary seeds between rounds.
            # No reloading model, clearing cache or artificial cooling.
            labels=list(CASES)
            schedule=[(VOICES[i%2],labels[(i//2)%len(labels)],42+i//(2*len(labels))) for i in range(a.turns)]
        else:
            labels=list(TEXTS) if a.mode=="matrix" else ["short","ru","en","mixed","long","stress","es"]
            schedule=[(v,label,42) for label in labels for v in VOICES]
        report["expected_turns"]=len(schedule)
        report["status"]="running"
        checkpoint()
        for i,(voice,label,seed) in enumerate(schedule):
            print(f"{name} {i+1}/{len(schedule)} {voice} {label}",flush=True)
            audio,rate,row=run_turn(mx,model,refs_map[voice],CASES[label],seed,policy,a.mode=="playback")
            row.update(voice=voice,label=label,seed=seed,index=i)
            report["rows"].append(row)
            if a.mode!="soak" or i<2*len(CASES):
                save(directory/voice/(label+".wav"),audio,rate)
            checkpoint()
            print(f"  first={row['first_ready_s']:.3f}s total={row['generation_s']:.3f}s "
                  f"RTF={row['rtf']:.3f} DAC={row.get('first_dac_s')} "
                  f"starvation={row.get('starvation_s')}",flush=True)
        if not stats["hits"] or stats["misses"]!=2:
            raise RuntimeError("Expected exactly two cached reference encodings and cache hits")
        report["status"]="ok"
    except Exception as exc:
        import traceback
        traceback.print_exc()
        report.update(status="error",error=str(exc))
    finally:
        checkpoint()
    return int(report["status"]!="ok")

def self_test():
    for parts in CASES.values():
        for policy in ("sentences","adaptive"):
            assert " ".join(chunks(parts,policy))==" ".join(parts)
            assert chunks(parts,policy)[0]==parts[0]
    assert chunks(["a.","b."],"whole")==["a. b."]
    assert percentile([1,2,3,4],.95)==4
    assert summarize([])["turns"]==0
    # Fake deterministic encoder: cache keys must distinguish voices and settings.
    import tempfile
    class FakeMX:
        @staticmethod
        def eval(*args): pass
        @staticmethod
        def synchronize(): pass
    class FakeModel:
        def _encode_wav(self, audio_input, padding_mode="right"):
            return object()
    with tempfile.TemporaryDirectory() as d:
        a,b=Path(d)/"a.wav",Path(d)/"b.wav"
        a.write_bytes(b"a"); b.write_bytes(b"b")
        model=FakeModel()
        stats={"encoder_calls":0,"hits":0,"misses":0,"encode_s":0.}
        install_two_refs(FakeMX,model,{"a":a,"b":b},stats)
        x=model._encode_wav(str(a))
        y=model._encode_wav(str(b))
        assert x is not y
        assert model._encode_wav(str(a)) is x
        assert model._encode_wav(str(b)) is y
        assert stats["hits"]==2 and stats["misses"]==2
        a.write_bytes(b"changed")
        assert model._encode_wav(str(a)) is not x
        assert model._encode_wav(str(a),padding_mode="left") is not x
    print("Segmentation, report and reference-cache isolation checks passed.")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode",choices=("matrix","playback","soak","self-test"))
    p.add_argument("--profile",choices=PROFILES,default=None)
    p.add_argument("--daniel",type=Path)
    p.add_argument("--puck",type=Path,default=Path.home()/"ai-tutor-validation/voices/puck.wav")
    p.add_argument("--voice-root",type=Path,default=ROOT)
    p.add_argument("--output",type=Path,default=OUT/"runtime-v1")
    p.add_argument("--cache-mib",type=int,choices=(256,512,1024))
    p.add_argument("--turns",type=int,default=100)
    p.add_argument("--worker",action="store_true",help=argparse.SUPPRESS)
    a=p.parse_args()
    if a.mode=="self-test": self_test();return 0
    # Until the ending regression is resolved, do not default to compilation
    # or sentence splitting in audible playback.
    if a.profile is None:
        a.profile="whole-control" if a.mode=="playback" else "control"
    if not 2<=a.turns<=200: p.error("turns must be 2..200")
    a.output=a.output.expanduser().resolve()
    if a.output.is_relative_to(ROOT) or a.output.is_relative_to(a.voice_root.resolve()):
        p.error("output must be outside repositories")
    a.daniel=a.daniel or refs(a.voice_root).get("daniel")
    if a.daniel is None: p.error("Daniel WAV missing; pass --daniel")
    a.daniel=a.daniel.expanduser().resolve()
    a.puck=a.puck.expanduser().resolve()
    if not a.daniel.is_file() or not a.puck.is_file(): p.error("Both reference WAVs must exist")
    if a.worker: return worker(a)
    if a.mode=="playback":
        try: import sounddevice
        except ImportError: p.error("Install sounddevice in the benchmark venv: python -m pip install sounddevice")
    base=a.output/a.mode/time.strftime("%Y%m%d-%H%M%S")
    base.mkdir(parents=True,exist_ok=False)
    outcomes={}
    for name in ([n for n in PROFILES if n!="whole-control"] if a.mode=="matrix" else [a.profile]):
        command=[sys.executable,"-u",str(Path(__file__).resolve()),a.mode,"--worker",
                 "--profile",name,"--daniel",str(a.daniel),"--puck",str(a.puck),
                 "--output",str(base),"--turns",str(a.turns)]
        if a.cache_mib is not None: command+=["--cache-mib",str(a.cache_mib)]
        proc=subprocess.Popen(command)
        path=base/name/"metrics.json"
        last_stamp=None
        last_progress=time.monotonic()
        try:
            while proc.poll() is None:
                if path.exists():
                    stamp=path.stat().st_mtime_ns
                    if stamp!=last_stamp:
                        last_stamp=stamp
                        last_progress=time.monotonic()
                # Allow up to 180 seconds for cold load, then 90 seconds per
                # warmup/turn. Kill only the isolated benchmark worker.
                budget=180 if last_stamp is None else 90
                if path.exists():
                    try:
                        if json.loads(path.read_text()).get("status")=="loading": budget=180
                    except (OSError,ValueError): pass
                if time.monotonic()-last_progress>budget:
                    proc.kill()
                    proc.wait()
                    outcomes[name]="timeout"
                    print(name,"watchdog timeout",flush=True)
                    break
                time.sleep(.5)
        finally:
            if proc.poll() is None: proc.kill();proc.wait()
        report=json.loads(path.read_text()) if path.exists() else {}
        outcomes.setdefault(name,report.get("status",f"exit_{proc.returncode}"))
        if proc.returncode and outcomes[name]=="ok": outcomes[name]=f"exit_{proc.returncode}"
        atomic_json(base/"outcomes.json",outcomes)
    summary={}
    for name,status in outcomes.items():
        path=base/name/"metrics.json"
        report=json.loads(path.read_text()) if path.exists() else {}
        summary[name]={"status":status,"stats":report.get("stats"),"summary":report.get("summary"),
                       "cache_mib":report.get("cache_mib"),
                       "by_voice":{v:summarize([r for r in report.get("rows",[]) if r["voice"]==v]) for v in VOICES}}
        s=report.get("summary",{})
        print(name,status,"first p95",s.get("first_ready_s",{}).get("p95"),
              "RTF p95",s.get("rtf",{}).get("p95"),"peak",s.get("peak_bytes",{}).get("max"))
    atomic_json(base/"summary.json",summary)
    print("Results:",base)
    return int(any(x!="ok" for x in outcomes.values()))

if __name__=="__main__":
    try: raise SystemExit(main())
    except KeyboardInterrupt:
        print("Stopped; completed checkpoints retained.",file=sys.stderr)
        raise SystemExit(130)
