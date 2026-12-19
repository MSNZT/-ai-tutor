#!/usr/bin/env python3
"""Offline VoxCPM2 voice auditions and warm/cold speed measurements on Apple Silicon.

Run with the already working tts-benchmark .venv-mlx Python. Model downloads
are the only network use; no CLI transcription, tutor, learner DB or LLM.
"""
import argparse
import hashlib
import inspect
import json
import os
from pathlib import Path
import platform
import resource
import statistics
import subprocess
import sys
import time
import traceback

from tts_listening_benchmark import BLOCKS, ROOT, announce, play, write_json

OUT = Path.home() / "ai-tutor-validation" / "voxcpm2-benchmark"
VARIANTS = {q: "mlx-community/VoxCPM2-" + q for q in ("8bit", "4bit", "bf16")}
SHORT = [
    ("ru", "Привет! Рад тебя видеть. Как твоё самочувствие сегодня?"),
    ("en", "Hey! It's really nice to see you again. How are you doing today?"),
    ("mixed", "Отлично! Теперь скажи: Nice to meet you. Обрати внимание на произношение meet."),
]
SPEED_TEXTS = SHORT + [("long", BLOCKS[2][2])]
DESIGNS = {
    "warm-male": "A warm, relaxed adult male language tutor with a natural conversational voice, clear articulation, and friendly expressive intonation.",
    "young-male": "A friendly young adult male, natural spontaneous conversational delivery, gentle humor, medium pitch, clear articulation.",
    "calm-male": "A calm adult male with a soft low-mid voice, patient and engaging, natural spoken delivery, not a radio announcer.",
    "warm-female": "A warm adult female language tutor, friendly conversational delivery, clear articulation and natural expressive intonation.",
}

def refs(root):
    paths = {}
    for folder in (root/"resources/voices", root/"voices", ROOT/"resources/voices", ROOT/"voices"):
        for p in sorted(folder.glob("*.wav")):
            paths.setdefault(p.stem, p.resolve())
    return paths

def parse():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("voices", "speed", "play", "list"))
    p.add_argument("--voice-root", type=Path, default=Path(os.environ.get("AI_TUTOR_VOICE_ROOT", str(ROOT))))
    p.add_argument("--output", type=Path, default=OUT)
    p.add_argument("--variant", choices=VARIANTS, default="8bit")
    p.add_argument("--variants", nargs="+", choices=VARIANTS, default=["8bit", "4bit"])
    p.add_argument("--voice", default="daniel")
    p.add_argument("--reference", type=Path)
    p.add_argument("--only", nargs="+", help="Reference stems or design names for voices/play")
    p.add_argument("--design", action="store_true", help="Include experimental designed voices, not fixed speaker IDs")
    p.add_argument("--full", action="store_true", help="Audition all five original passages instead of three short ones")
    p.add_argument("--steps", nargs="+", type=int, default=[3,5,7,10])
    p.add_argument("--repeats", type=int, default=3)
    p.add_argument("--no-play", action="store_true")
    p.add_argument("--stream", action="store_true", help="Also test native streaming if explicitly exposed by the installed API")
    p.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    a = p.parse_args()
    a.voice_root = a.voice_root.expanduser().resolve()
    a.output = a.output.expanduser().resolve()
    if a.reference: a.reference = a.reference.expanduser().resolve()
    if not 1 <= a.repeats <= 10 or any(not 1 <= s <= 30 for s in a.steps):
        p.error("repeats must be 1..10, steps 1..30")
    if a.output.is_relative_to(ROOT) or a.output.is_relative_to(a.voice_root):
        p.error("output must be outside both repos")
    return a

def setup(variant):
    import mlx.core as mx
    from mlx_audio.tts.utils import load_model
    from importlib.metadata import version
    # Match the existing voice checkout cache limit.
    mx.set_cache_limit(1024**3)
    start = time.perf_counter()
    model = load_model(VARIANTS[variant])
    # Force materialization where supported; cold first inference is recorded separately.
    mx.eval(model.parameters())
    mx.synchronize()
    elapsed = time.perf_counter() - start
    sig = inspect.signature(model.generate)
    meta = {"model": VARIANTS[variant], "load_s": elapsed,
            "mlx": version("mlx"), "mlx_audio": version("mlx-audio"),
            "generate_signature": str(sig), "stream_explicit": "stream" in sig.parameters,
            "cache_limit_bytes": 1024**3}
    return mx, model, meta

def render(mx, model, text, steps, ref=None, instruct=None, streaming=False):
    import numpy as np
    mx.random.seed(42)
    opts = dict(text=text, inference_timesteps=steps, cfg_value=2.0)
    if ref: opts["ref_audio"] = str(ref)
    if instruct: opts["instruct"] = instruct
    if streaming: opts["stream"] = True
    chunks, rate, times, sizes = [], None, [], []
    start = time.perf_counter()
    for result in model.generate(**opts):
        # Materialize before measuring first available audio.
        x = np.asarray(result.audio, dtype=np.float32).reshape(-1).copy()
        if not x.size: continue
        if not np.all(np.isfinite(x)): raise ValueError("Nonfinite audio")
        if rate is not None and rate != result.sample_rate: raise ValueError("Sample rate changed")
        rate = result.sample_rate
        chunks.append(x)
        times.append(time.perf_counter()-start)
        sizes.append(len(x))
    mx.synchronize()
    elapsed = time.perf_counter()-start
    if not chunks or not rate: raise ValueError("No audio")
    audio = np.concatenate(chunks)
    duration = len(audio)/rate
    # Earliest playback schedule, no actual device time; only valid if chunks
    # are incremental, as the model's stream API promises.
    available_until = 0.
    stalls = 0.
    for t, n in zip(times, sizes):
        if available_until and t > available_until: stalls += t - available_until
        available_until = max(t, available_until) + n/rate
    peak = float(np.max(np.abs(audio)))
    if peak == 0: raise ValueError("Silent output")
    row = {"generation_s": elapsed, "duration_s": duration, "rtf": elapsed/duration,
           "first_audio_result_s": times[0], "result_count": len(chunks),
           "first_result_duration_s": sizes[0]/rate, "stream_requested": streaming,
           "estimated_buffer_gap_s": stalls if streaming and len(chunks)>1 else None,
           "rate": int(rate), "peak": peak, "mlx_peak_bytes": mx.get_peak_memory(),
           "rss_peak_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}
    return audio, rate, row

def save(path, audio, rate):
    import numpy as np
    import soundfile as sf
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(path.with_name(path.stem+"-raw.wav"), audio, rate, subtype="FLOAT")
    rms = float(np.sqrt(np.mean(audio.astype(np.float64)**2)))
    gain = min(.063/max(rms,1e-8), .95/float(np.max(np.abs(audio))))
    sf.write(path, audio*gain, rate, subtype="PCM_16")

def reference_hash(p):
    return hashlib.sha256(p.read_bytes()).hexdigest() if p else None

def voices(a):
    choices = {n:(p,None) for n,p in refs(a.voice_root).items()}
    if a.design: choices.update({n:(None,v) for n,v in DESIGNS.items() if n not in choices})
    if a.reference: choices[a.voice] = (a.reference,None)
    if a.only:
        missing = set(a.only)-choices.keys()
        if missing: raise ValueError("Unknown voice: "+", ".join(sorted(missing)))
        choices = {n:choices[n] for n in a.only}
    if not choices: raise ValueError("No local WAV voices found; pass --design or --reference")
    if not a.only and "daniel" in choices:
        choices = {"daniel":choices["daniel"], **choices}
    base = a.output/"voices"/a.variant
    base.mkdir(parents=True,exist_ok=True)
    mx,model,meta = setup(a.variant)
    report = {"metadata":meta,"voices":{},"steps":7,"cfg":2.0,"seed":42}
    blocks = [(b,t) for b,_,t in BLOCKS] if a.full else SHORT
    for name,(ref,instruction) in choices.items():
        print("\nVoice:",name,flush=True)
        if not a.no_play: announce(name)
        entry = {"reference":str(ref) if ref else None,"reference_sha256":reference_hash(ref),
                 "instruction":instruction,"rows":[]}
        report["voices"][name]=entry
        # Designed voice is generated once; use its first RU clip as the
        # reference for EN/mixed, to test stable speaker identity.
        for idx,(label,text) in enumerate(blocks):
            row={"block":label,"text":text}
            entry["rows"].append(row)
            path=base/name/(label+".wav")
            try:
                audio,rate,metrics=render(mx,model,text,7,ref=ref,instruct=instruction if not ref else None)
                save(path,audio,rate)
                row.update(metrics,status="ok")
                print(f"{label}: {metrics['generation_s']:.2f}s, RTF {metrics['rtf']:.3f}",flush=True)
                if ref is None:
                    ref=path.with_name(path.stem+"-raw.wav")
                    entry["generated_reference"]=str(ref)
                if not a.no_play:
                    play(path)
                    time.sleep(.7)
            except Exception as exc:
                row.update(status="error",error=str(exc))
                traceback.print_exc()
            finally:
                write_json(base/"voices.json",report)
    return 0 if all(r.get("status")=="ok" for e in report["voices"].values() for r in e["rows"]) else 1

def speed(a):
    ref = a.reference or refs(a.voice_root).get(a.voice)
    if ref is None or not ref.is_file(): raise ValueError("Choose an existing --voice or --reference")
    directory=a.output/"speed"/a.variant
    directory.mkdir(parents=True,exist_ok=True)
    mx,model,meta=setup(a.variant)
    report={"metadata":meta,"reference":str(ref),"reference_sha256":reference_hash(ref),
            "seed":42,"cfg":2.0,"rows":[]}
    def trial(label,text,steps,rep,streaming,kind):
        row={"label":label,"text":text,"steps":steps,"repeat":rep,"kind":kind,"stream":streaming}
        report["rows"].append(row)
        try:
            audio,rate,metrics=render(mx,model,text,steps,ref=ref,streaming=streaming)
            row.update(metrics,status="ok")
            print(f"{a.variant} {steps} steps {label} {kind} #{rep}: {metrics['generation_s']:.3f}s | first {metrics['first_audio_result_s']:.3f}s | RTF {metrics['rtf']:.3f} | {metrics['result_count']} chunks",flush=True)
            if rep==0 and kind=="measured":
                save(directory/f"{steps:02d}-{'stream' if streaming else 'batch'}-{label}.wav",audio,rate)
        except Exception as exc:
            row.update(status="error",error=str(exc))
            traceback.print_exc()
        finally: write_json(directory/"metrics.json",report)
    trial("cold",SHORT[0][1],7,0,False,"cold")
    # Keep one model in memory, no playback inside timings. Repeat same
    # seed/text to isolate settings, preserve warmup separately.
    modes=[False]
    if a.stream and meta["stream_explicit"]: modes.append(True)
    elif a.stream: print("Streaming skipped: generate signature has no explicit stream argument.",flush=True)
    for streaming in modes:
        for steps in dict.fromkeys(a.steps):
            trial("warmup","Hello, let's begin.",steps,0,streaming,"warmup")
            for rep in range(a.repeats):
                for label,text in SPEED_TEXTS:
                    trial(label,text,steps,rep,streaming,"measured")
    return 0 if all(r["status"]=="ok" for r in report["rows"]) else 1

def summarize(a):
    result=[]
    for q in a.variants:
        path=a.output/"speed"/q/"metrics.json"
        if not path.is_file(): continue
        data=json.loads(path.read_text())
        groups={}
        for row in data["rows"]:
            if row["kind"]=="measured" and row["status"]=="ok":
                groups.setdefault((row["steps"],row["stream"],row["label"]),[]).append(row)
        for (steps,stream,label),rs in groups.items():
            item=dict(variant=q,steps=steps,stream=stream,label=label,n=len(rs),
                      median_generation_s=statistics.median(r["generation_s"] for r in rs),
                      median_first_s=statistics.median(r["first_audio_result_s"] for r in rs),
                      median_rtf=statistics.median(r["rtf"] for r in rs),
                      peak_mlx_bytes=max(r["mlx_peak_bytes"] for r in rs))
            result.append(item)
    write_json(a.output/"speed-summary.json",result)
    print("\nVariant Steps Stream Text N Gen(s) First(s) RTF")
    for x in result:
        print(f"{x['variant']:5} {x['steps']:2} {str(x['stream']):5} {x['label']:6} {x['n']} {x['median_generation_s']:.2f} {x['median_first_s']:.2f} {x['median_rtf']:.3f}")
    print("RTF below 1 means faster than audio duration; first result is not speaker TTFA.")

def playback(a):
    base=a.output/"voices"/a.variant
    files=list(base.glob("*/*.wav"))
    files=[p for p in files if not p.stem.endswith("-raw") and (not a.only or p.parent.name in a.only)]
    if not files: raise ValueError("No saved audition WAVs")
    order={n:i for i,(n,_) in enumerate(SHORT)}
    last=None
    for p in sorted(files,key=lambda p:(p.parent.name!="daniel",p.parent.name,order.get(p.stem,99),p.name)):
        if p.parent.name!=last:
            last=p.parent.name
            announce(last)
        play(p)
        time.sleep(.7)

def main():
    a=parse()
    if a.mode=="list":
        for name,path in refs(a.voice_root).items(): print(name,path)
        return 0
    if platform.system()!="Darwin" or platform.machine()!="arm64":
        raise RuntimeError("Requires Apple Silicon macOS")
    a.output.mkdir(parents=True,exist_ok=True)
    if a.mode=="play": playback(a);return 0
    if a.mode=="voices": return voices(a)
    if a.worker: return speed(a)
    codes=[]
    # Fresh process per quantization, no simultaneous resident models.
    for q in dict.fromkeys(a.variants):
        args=[sys.executable,"-u",str(Path(__file__).resolve()),"speed","--worker",
              "--variant",q,"--output",str(a.output),"--voice-root",str(a.voice_root),
              "--voice",a.voice,"--steps",*map(str,a.steps),"--repeats",str(a.repeats)]
        if a.reference: args += ["--reference",str(a.reference)]
        if a.stream: args += ["--stream"]
        with (a.output/f"speed-{q}.log").open("w",encoding="utf-8") as log:
            proc=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,bufsize=1)
            try:
                for line in proc.stdout:
                    print(line,end="",flush=True);log.write(line);log.flush()
                codes.append(proc.wait())
            except KeyboardInterrupt:
                if proc.poll() is None: proc.terminate()
                proc.wait()
                raise
        summarize(a)
    return int(any(codes))

if __name__=="__main__":
    try: raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nStopped; saved results retained.",file=sys.stderr)
        raise SystemExit(130)
