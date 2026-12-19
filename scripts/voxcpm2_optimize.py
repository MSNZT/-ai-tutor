#!/usr/bin/env python3
"""Isolated Daniel Friendly 4-bit/7-step optimization benchmark.

No app imports, learner state, LLM or microphone. Every profile runs in a
fresh process, with a hard wall-clock timeout. Audition WAVs are preserved.
"""
import argparse
import inspect
import json
from pathlib import Path
import statistics
import subprocess
import sys
import time

from voxcpm2_benchmark import ROOT, OUT, refs, setup, save, play, announce, write_json
from voxcpm2_voice_catalog import synth
from voxcpm2_daniel_styles import STYLES

PROFILES = ("baseline", "cache", "compile", "cache-compile", "sentences", "cache-sentences")
TEXTS = {
    "ru": ["Привет! Рад тебя видеть.", "Как твоё самочувствие сегодня?"],
    "en": ["Hey! It's really nice to see you again.", "How are you doing today?"],
    "mixed": ["Отлично! Теперь скажи: Nice to meet you.", "Обрати внимание на произношение meet."],
    "long": ["Привет! Рад тебя видеть.", "Сегодня мы научимся здороваться по-английски.",
             "Послушай: Hi, my name is Alex.", "Теперь попробуй самостоятельно.",
             "Отлично! А теперь скажи: Nice to meet you.",
             "Обрати внимание на произношение слова meet.", "Слышишь разницу между ship и sheep?"],
}

def install_cache(mx, model, ref, stats):
    original = getattr(model, "_encode_wav", None)
    if not callable(original):
        return "unsupported: _encode_wav absent"
    signature = inspect.signature(original)
    values = {}
    def wrapped(*args, **kwargs):
        stats["encoder_calls"] += 1
        # Only cache the exact fixed reference path and scalar settings.
        # Other audio inputs, prompt continuation and arrays are untouched.
        try:
            bound = signature.bind(*args, **kwargs)
            bound.apply_defaults()
            arguments = list(bound.arguments.items())
            first = arguments[0][1]
            eligible = isinstance(first, (str, Path)) and Path(first).resolve() == ref
            eligible = eligible and all(isinstance(v, (str, int, float, bool, type(None))) for _,v in arguments[1:])
            key = tuple((k, str(v) if isinstance(v, Path) else v) for k,v in arguments)
            stat = ref.stat()
            key = (key, stat.st_mtime_ns, stat.st_size)
        except (TypeError, ValueError, OSError, IndexError):
            eligible = False
        if not eligible:
            return original(*args, **kwargs)
        if key in values:
            stats["hits"] += 1
            return values[key]
        started = time.perf_counter()
        result = original(*args, **kwargs)
        mx.eval(result)
        mx.synchronize()
        stats["misses"] += 1
        stats["encode_s"] += time.perf_counter() - started
        values.clear()
        values[key] = result
        return result
    object.__setattr__(model, "_encode_wav", wrapped)
    return "installed; effectiveness requires observed hits"

def install_compile(mx, model, stats):
    decoder = getattr(model, "feat_decoder", None)
    estimator = getattr(decoder, "estimator", None)
    if not callable(estimator):
        return "unsupported: feat_decoder.estimator absent"
    compiled = mx.compile(estimator)
    def wrapped(*args, **kwargs):
        stats["compiled_calls"] += 1
        return compiled(*args, **kwargs)
    # This process owns the model; the replacement never touches app files.
    object.__setattr__(decoder, "estimator", wrapped)
    return "installed; warmup includes any compilation cost"

def render(mx, model, ref, parts, segmented):
    import numpy as np
    # Keep words and punctuation intact. Do not split alphabet changes.
    texts = parts if segmented else [" ".join(parts)]
    arrays, schedule = [], []
    rate = None
    started = time.perf_counter()
    first = None
    available_until = 0.
    gaps = 0.
    for index, text in enumerate(texts):
        print(f"  fragment {index+1}/{len(texts)}: {text}", flush=True)
        audio, sr, _ = synth(mx, model, text, 42, 7, reference=ref, instruction=STYLES["friendly"])
        if rate is not None and sr != rate:
            raise ValueError("Sample rate changed")
        rate = sr
        ready = time.perf_counter() - started
        if first is None: first = ready
        if arrays:
            # Explicit, modest sentence boundary; no trimming of endings.
            pause = round(rate * .10)
            arrays.append(np.zeros(pause, dtype=np.float32))
            available_until += pause / rate
            gaps += max(0., ready - available_until)
        available_until = max(ready, available_until) + len(audio)/rate
        arrays.append(audio)
        schedule.append({"text": text, "ready_s": ready, "duration_s": len(audio)/rate})
    elapsed = time.perf_counter() - started
    audio = np.concatenate(arrays)
    return audio, rate, {"generation_s": elapsed, "first_ready_s": first,
                         "duration_s": len(audio)/rate, "rtf": elapsed/(len(audio)/rate),
                         "estimated_playback_gap_s": gaps if segmented else None,
                         "fragments": schedule}

def worker(a):
    profile = a.profiles[0]
    directory = a.output / profile
    directory.mkdir(parents=True, exist_ok=True)
    ref = a.reference.resolve()
    stats = {"encoder_calls":0,"hits":0,"misses":0,"encode_s":0.,"compiled_calls":0}
    report = {"profile": profile, "reference": str(ref), "steps":7, "cfg":2.0,
              "instruction":STYLES["friendly"],"stats":stats,"rows":[]}
    def checkpoint():
        write_json(directory/"metrics.json", report)
    try:
        mx, model, meta = setup("4bit")
        report["metadata"] = meta
        report["cache"] = install_cache(mx, model, ref, stats) if "cache" in profile else "disabled"
        report["compile"] = install_compile(mx, model, stats) if "compile" in profile else "disabled"
        checkpoint()
        segmented = "sentences" in profile
        print("Warmup", profile, flush=True)
        start = time.perf_counter()
        render(mx, model, ref, ["Hello, let's begin."], False)
        report["warmup_s"] = time.perf_counter()-start
        checkpoint()
        for rep in range(a.repeats):
            for label, parts in TEXTS.items():
                print(f"{profile} {label} repeat {rep+1}/{a.repeats}", flush=True)
                audio, rate, row = render(mx, model, ref, parts, segmented)
                row.update(label=label, repeat=rep, peak_mlx_bytes=mx.get_peak_memory())
                report["rows"].append(row)
                if rep == 0:
                    save(directory/(label+".wav"), audio, rate)
                checkpoint()
                print(f"  total={row['generation_s']:.3f}s first={row['first_ready_s']:.3f}s RTF={row['rtf']:.3f}", flush=True)
        report["status"] = "ok"
        if "cache" in profile and not stats["hits"]:
            report["status"] = "no_cache_hits"
        if "compile" in profile and not stats["compiled_calls"]:
            report["status"] = "no_compiled_calls"
    except Exception as exc:
        import traceback
        traceback.print_exc()
        report.update(status="error",error=str(exc))
    finally:
        checkpoint()
    return int(report["status"]!="ok")

def summary(a, outcomes):
    result = []
    print("\nProfile | status | long first (s) | long total (s) | gap (s) | cache hits")
    for profile in a.profiles:
        path = a.output/profile/"metrics.json"
        report = json.loads(path.read_text()) if path.is_file() else {}
        entry = {"profile":profile,"status":outcomes.get(profile,report.get("status","missing")),
                 "stats":report.get("stats",{}),"warmup_s":report.get("warmup_s"),"texts":{}}
        for label in TEXTS:
            rows = [r for r in report.get("rows",[]) if r["label"]==label]
            if not rows: continue
            entry["texts"][label] = {k:statistics.median(r[k] for r in rows)
                for k in ("generation_s","first_ready_s","duration_s","rtf","peak_mlx_bytes")}
            entry["texts"][label]["n"] = len(rows)
            gaps = [r["estimated_playback_gap_s"] for r in rows if r["estimated_playback_gap_s"] is not None]
            entry["texts"][label]["estimated_gap_s"] = statistics.median(gaps) if gaps else None
        result.append(entry)
        row=entry["texts"].get("long",{})
        print(profile,entry["status"],row.get("first_ready_s"),row.get("generation_s"),
              row.get("estimated_gap_s"),entry["stats"].get("hits"),sep=" | ")
    write_json(a.output/"summary.json",result)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--profiles",nargs="+",choices=PROFILES,default=list(PROFILES))
    p.add_argument("--reference",type=Path)
    p.add_argument("--voice-root",type=Path,default=ROOT)
    p.add_argument("--output",type=Path,default=OUT/"optimization-v1")
    p.add_argument("--repeats",type=int,default=2)
    p.add_argument("--timeout",type=int,default=240,help="Hard wall-clock seconds per isolated profile")
    p.add_argument("--play-only",action="store_true")
    p.add_argument("--label",choices=TEXTS,default="long",help="Text for playback")
    p.add_argument("--worker",action="store_true",help=argparse.SUPPRESS)
    a=p.parse_args()
    a.output=a.output.expanduser().resolve()
    if not 1<=a.repeats<=5 or not 30<=a.timeout<=1800: p.error("Invalid repeats or timeout")
    if a.output.is_relative_to(ROOT) or a.output.is_relative_to(a.voice_root.resolve()):
        p.error("Output must be outside repositories")
    if a.play_only:
        for profile in a.profiles:
            path=a.output/profile/(a.label+".wav")
            if path.is_file(): announce(profile);play(path);time.sleep(.7)
        return 0
    a.reference=(a.reference or refs(a.voice_root).get("daniel"))
    if not a.reference or not a.reference.expanduser().is_file(): p.error("Daniel reference WAV not found")
    a.reference=a.reference.expanduser().resolve()
    if a.worker: return worker(a)
    a.output.mkdir(parents=True,exist_ok=True)
    outcomes={}
    for profile in a.profiles:
        print("\n=== "+profile+" ===",flush=True)
        # Clear old metrics so a timed out profile cannot reuse a stale result.
        old=a.output/profile/"metrics.json"
        if old.exists(): old.unlink()
        cmd=[sys.executable,"-u",str(Path(__file__).resolve()),"--worker","--profiles",profile,
             "--reference",str(a.reference),"--output",str(a.output),"--repeats",str(a.repeats)]
        try:
            proc=subprocess.run(cmd,timeout=a.timeout)
            path=a.output/profile/"metrics.json"
            outcomes[profile]=json.loads(path.read_text()).get("status","incomplete") if path.is_file() else f"exit_{proc.returncode}"
        except subprocess.TimeoutExpired:
            outcomes[profile]="timeout"
            print(f"{profile}: exceeded {a.timeout}s; continuing.",flush=True)
        write_json(a.output/"outcomes.json",outcomes)
    summary(a,outcomes)
    return int(any(s!="ok" for s in outcomes.values()))
if __name__=="__main__":
    try: raise SystemExit(main())
    except KeyboardInterrupt:
        print("Stopped; completed metrics retained.",file=sys.stderr)
        raise SystemExit(130)
