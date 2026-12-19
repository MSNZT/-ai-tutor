#!/usr/bin/env python3
"""Quality-first whole-utterance benchmark. No independent sentence synthesis.

Run isolated profile workers via subprocess. Compare identical texts, seeds,
references and conditioning, with the original normalized WAV/afplay path.
No tutor state, microphone, LLM or changes to installed model libraries.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time
import hashlib
import statistics
import inspect
from voxcpm2_benchmark import ROOT, OUT, refs, setup, save, play, render, reference_hash
from voxcpm2_daniel_styles import STYLES
from voxcpm2_runtime_validation import install_two_refs, atomic_json, memory
from voxcpm2_optimize import install_compile
from tts_listening_benchmark import BLOCKS

PROFILES = ("baseline", "cache", "cache-compile")
VOICES = ("puck", "daniel-friendly")
# Preserve each voice's originally approved conditioning.
STYLES_BY_VOICE = {"puck": None, "daniel-friendly": STYLES["friendly"]}
CASES = {b[0]:b[2] for b in BLOCKS}
CASES.update({
    "short-ru":"Привет! Как твоё самочувствие сегодня?",
    "short-en":"Nice to meet you! How are you doing?",
    "short-mixed":"Отлично! Теперь скажи: Nice to meet you.",
    "ending":"Послушай: ship, sheep, think, this, three, world, comfortable.",
})
MIB=1024**2

def worker(a):
    import numpy as np
    name=a.profile
    directory=a.output/name
    refs_map={"puck":a.puck,"daniel-friendly":a.daniel}
    stats={"encoder_calls":0,"hits":0,"misses":0,"encode_s":0.,"compiled_calls":0}
    report={"profile":name,"status":"loading","rows":[],"stats":stats,
            "steps":7,"cfg":2.0,"seed":42,"cache_limit_mib":1024,
            "voices":{v:{"reference":str(p),"sha256":reference_hash(p),
                         "instruction":STYLES_BY_VOICE[v]} for v,p in refs_map.items()}}
    def checkpoint(): atomic_json(directory/"metrics.json",report)
    checkpoint()
    try:
        mx,model,meta=setup("4bit")
        report["metadata"]=meta
        # Audit installed implementation, without upgrading or patching it.
        report["stream_methods"]=[n for n in dir(model) if "stream" in n.lower() and callable(getattr(model,n,None))]
        try:
            src=inspect.getsource(model.generate)
            report["generate_source_sha256"]=hashlib.sha256(src.encode()).hexdigest()
            report["generate_source_yield_count"]=sum(1 for line in src.splitlines() if line.lstrip().startswith("yield "))
        except (OSError,TypeError):
            pass
        if name!="baseline":
            install_two_refs(mx,model,refs_map,stats)
        if name=="cache-compile":
            report["compile_status"]=install_compile(mx,model,stats)
        report["status"]="warming"
        checkpoint()
        for v in VOICES:
            render(mx,model,"Hello, let's begin.",7,ref=refs_map[v],instruct=STYLES_BY_VOICE[v])
        if name=="cache-compile" and not stats["compiled_calls"]:
            raise RuntimeError("Compiled estimator not exercised")
        if hasattr(mx,"reset_peak_memory"): mx.reset_peak_memory()
        report["status"]="running"
        checkpoint()
        for rep in range(a.repeats):
            for label in a.labels:
                for v in VOICES:
                    text=CASES[label]
                    print(name,v,label,rep+1,flush=True)
                    audio,rate,row=render(mx,model,text,7,ref=refs_map[v],instruct=STYLES_BY_VOICE[v])
                    if np.sqrt(np.mean(audio.astype(np.float64)**2))<1e-6:
                        raise ValueError("Nearly silent output")
                    row.update(voice=v,label=label,repeat=rep,text=text,memory=memory(mx),
                               audio_sha256=hashlib.sha256(audio.tobytes()).hexdigest())
                    if rep==0: save(directory/v/(label+".wav"),audio,rate)
                    report["rows"].append(row)
                    checkpoint()
                    print(f"  total={row['generation_s']:.3f}s RTF={row['rtf']:.3f}",flush=True)
        if name!="baseline" and (stats["misses"]!=2 or not stats["hits"]):
            raise RuntimeError("Reference cache not isolated or not used")
        report["status"]="ok"
    except Exception as exc:
        import traceback
        traceback.print_exc()
        report.update(status="error",error=str(exc))
    finally: checkpoint()
    return int(report["status"]!="ok")

def comparison(base, outcomes):
    import numpy as np
    import soundfile as sf
    reports={}
    for name in PROFILES:
        p=base/name/"metrics.json"
        if p.is_file(): reports[name]=json.loads(p.read_text())
    baseline={(r["voice"],r["label"],r["repeat"]):r for r in reports.get("baseline",{}).get("rows",[])}
    result={}
    for name in PROFILES:
        report=reports.get(name,{})
        rows=report.get("rows",[])
        compared=[]
        for r in rows:
            key=(r["voice"],r["label"],r["repeat"])
            b=baseline.get(key)
            if not b: continue
            entry={"voice":key[0],"label":key[1],"repeat":key[2],
                   "same_waveform":r["audio_sha256"]==b["audio_sha256"],
                   "baseline_s":b["generation_s"],"optimized_s":r["generation_s"],
                   "duration_delta_s":r["duration_s"]-b["duration_s"]}
            if key[2]==0:
                x,sr=sf.read(base/"baseline"/key[0]/(key[1]+"-raw.wav"))
                y,sy=sf.read(base/name/key[0]/(key[1]+"-raw.wav"))
                if sr==sy and len(x)==len(y):
                    entry["max_abs_sample_delta"]=float(np.max(np.abs(x-y)))
                    entry["waveform_rmse"]=float(np.sqrt(np.mean((x-y)**2)))
            compared.append(entry)
        ratios=[r["baseline_s"]/r["optimized_s"] for r in compared if r["optimized_s"]>0]
        result[name]={"status":outcomes.get(name,"missing"),"turns":len(rows),
                      "exact_matches":sum(r["same_waveform"] for r in compared),
                      "compared":len(compared),"median_speedup":statistics.median(ratios) if ratios else None,
                      "peak_mlx_bytes":max((r["mlx_peak_bytes"] for r in rows),default=None),
                      "stats":report.get("stats"),"comparisons":compared}
        print(name,{k:v for k,v in result[name].items() if k not in ("comparisons","stats")},flush=True)
    atomic_json(base/"summary.json",result)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--daniel",type=Path)
    p.add_argument("--puck",type=Path,default=Path.home()/"ai-tutor-validation/voices/puck.wav")
    p.add_argument("--labels",nargs="+",choices=CASES,default=["short-ru","short-en","short-mixed","01-ru","03-mixed","ending"])
    p.add_argument("--repeats",type=int,default=1)
    p.add_argument("--profile",choices=PROFILES,default="baseline")
    p.add_argument("--output",type=Path,default=OUT/"whole-quality")
    p.add_argument("--play-only",action="store_true")
    p.add_argument("--worker",action="store_true",help=argparse.SUPPRESS)
    a=p.parse_args()
    a.output=a.output.expanduser().resolve()
    if a.output.is_relative_to(ROOT): p.error("Output must be outside repository")
    if not 1<=a.repeats<=3: p.error("Repeats must be 1..3")
    if a.play_only:
        runs=sorted(x for x in a.output.glob("*") if x.is_dir() and (x/"summary.json").is_file())
        if not runs: p.error("No completed run")
        base=runs[-1]
        print("Source:",base,flush=True)
        for label in a.labels:
            for v in VOICES:
                for name in PROFILES:
                    path=base/name/v/(label+".wav")
                    if path.is_file():
                        print(v,label,name,flush=True);play(path);time.sleep(.6)
        return 0
    a.daniel=a.daniel or refs(ROOT).get("daniel")
    if not a.daniel: p.error("Daniel reference missing")
    a.daniel=a.daniel.expanduser().resolve()
    a.puck=a.puck.expanduser().resolve()
    if not a.daniel.is_file() or not a.puck.is_file(): p.error("Both reference WAVs must exist")
    if a.worker: return worker(a)
    base=a.output/time.strftime("%Y%m%d-%H%M%S")
    base.mkdir(parents=True,exist_ok=False)
    outcomes={}
    for name in PROFILES:
        cmd=[sys.executable,"-u",str(Path(__file__).resolve()),"--worker","--profile",name,
             "--output",str(base),"--daniel",str(a.daniel),"--puck",str(a.puck),
             "--repeats",str(a.repeats),"--labels",*a.labels]
        try:
            proc=subprocess.run(cmd,timeout=300*a.repeats)
            path=base/name/"metrics.json"
            outcomes[name]=json.loads(path.read_text()).get("status","incomplete") if path.is_file() else f"exit_{proc.returncode}"
            if proc.returncode and outcomes[name]=="ok": outcomes[name]=f"exit_{proc.returncode}"
        except subprocess.TimeoutExpired:
            outcomes[name]="timeout"
        atomic_json(base/"outcomes.json",outcomes)
    comparison(base,outcomes)
    print("Saved:",base,flush=True)
    return int(any(s!="ok" for s in outcomes.values()))
if __name__=="__main__":
    raise SystemExit(main())
