#!/usr/bin/env python3
"""Compare longer ORIGINAL Kokoro am_puck reference recordings.

No VoxCPM2 self-cloning, no changes to original reference or application,
no independent sentence splitting in the target speech. Separate processes
for Kokoro reference generation and VoxCPM2 evaluation.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time
from voxcpm2_benchmark import ROOT, OUT, setup, save, play, render, reference_hash
from voxcpm2_whole_quality import CASES
from voxcpm2_runtime_validation import atomic_json

KOKORO="mlx-community/Kokoro-82M-bf16"
SENTENCES=[
    "Hey, it's really good to see you again. How has your day been so far?",
    "Take your time and tell me what you've been working on lately.",
    "If something feels difficult, we can work through it together.",
    "The important thing is to stay curious and enjoy the conversation.",
    "Now, imagine we're meeting for the very first time. What would you say?",
    "That's a great start. Let's try one more example before we move on.",
]
# Approximate durations; actual seconds are measured, never cut mid-word.
ENROLL={"ref-10":2,"ref-20":4,"ref-30":6}
LABELS=("short-ru","short-en","short-mixed","03-mixed","ending")

def generate_refs(base):
    import numpy as np
    import mlx.core as mx
    from mlx_audio.tts.utils import load_model
    model=load_model(KOKORO)
    report={}
    for name,n in ENROLL.items():
        text=" ".join(SENTENCES[:n])
        parts=[];rate=None
        started=time.perf_counter()
        mx.random.seed(42)
        for result in model.generate(text=text,voice="am_puck",lang_code="a",speed=1.0):
            x=np.asarray(result.audio,dtype=np.float32).reshape(-1).copy()
            if not x.size:continue
            if not np.isfinite(x).all():raise ValueError("Invalid Kokoro audio")
            if rate is not None and rate!=int(result.sample_rate):raise ValueError("Sample rate changed")
            rate=int(result.sample_rate)
            parts.append(x)
        if not parts or not rate:raise ValueError("Empty Kokoro reference")
        pcm=np.concatenate(parts)
        if np.max(np.abs(pcm))<1e-5:raise ValueError("Silent Kokoro reference")
        path=base/"references"/(name+".wav")
        save(path,pcm,rate)
        report[name]={"source":KOKORO,"voice":"am_puck","text":text,"duration_s":len(pcm)/rate,
                      "rate":rate,"generation_s":time.perf_counter()-started,
                      "sha256":reference_hash(path)}
        atomic_json(base/"references.json",report)
        print(name,round(len(pcm)/rate,2),"seconds",flush=True)

def evaluate(base,original):
    import numpy as np
    refmap={"original":original,**{n:base/"references"/(n+".wav") for n in ENROLL}}
    mx,model,meta=setup("4bit")
    report={"metadata":meta,"steps":7,"cfg":2.0,"seed":42,"instruction":None,
            "references":{n:{"path":str(p),"sha256":reference_hash(p)} for n,p in refmap.items()},
            "rows":[],"status":"running"}
    atomic_json(base/"metrics.json",report)
    try:
        # Keep identical unmodified synthesis settings, including no style
        # instruction, for each candidate. No cache wrapper is needed here.
        render(mx,model,"Hello, let's begin.",7,ref=original)
        for label in LABELS:
            for name,ref in refmap.items():
                print(name,label,flush=True)
                audio,rate,row=render(mx,model,CASES[label],7,ref=ref)
                if np.sqrt(np.mean(audio.astype(np.float64)**2))<1e-6:raise ValueError("Silent output")
                save(base/"auditions"/label/(name+".wav"),audio,rate)
                row.update(label=label,reference=name,text=CASES[label])
                report["rows"].append(row)
                atomic_json(base/"metrics.json",report)
        report["status"]="ok"
    except Exception as exc:
        report.update(status="error",error=str(exc))
        raise
    finally:
        atomic_json(base/"metrics.json",report)

def audition(base,labels,reference_only=False):
    for name in ENROLL:
        path=base/"references"/(name+".wav")
        if reference_only and path.is_file():
            print(name,flush=True);play(path)
    if reference_only:return
    for label in labels:
        for name in ("original",*ENROLL):
            path=base/"auditions"/label/(name+".wav")
            if path.is_file():
                print(label,name,flush=True);play(path);time.sleep(.4)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--original",type=Path,default=Path.home()/"ai-tutor-validation/voices/puck.wav")
    p.add_argument("--output",type=Path,default=OUT/"puck-reference-ab")
    p.add_argument("--play-only",action="store_true")
    p.add_argument("--references-only",action="store_true")
    p.add_argument("--labels",nargs="+",choices=LABELS,default=list(LABELS))
    p.add_argument("--no-play",action="store_true")
    p.add_argument("--worker",choices=("refs","eval"),help=argparse.SUPPRESS)
    a=p.parse_args()
    base=a.output.expanduser().resolve()
    if base.is_relative_to(ROOT):p.error("Use an output directory outside repository")
    original=a.original.expanduser().resolve()
    if a.worker=="refs":generate_refs(base);return 0
    if a.worker=="eval":evaluate(base,original);return 0
    if a.play_only or a.references_only:
        runs=sorted(x for x in base.glob("*") if x.is_dir() and (x/"references.json").is_file())
        if not runs:p.error("No saved reference auditions")
        audition(runs[-1],a.labels,a.references_only);return 0
    if not original.is_file():p.error("Original Puck reference is missing")
    base=base/time.strftime("%Y%m%d-%H%M%S")
    base.mkdir(parents=True,exist_ok=False)
    for worker,timeout in (("refs",900),("eval",420)):
        cmd=[sys.executable,"-u",str(Path(__file__).resolve()),"--worker",worker,
             "--output",str(base),"--original",str(original)]
        subprocess.run(cmd,check=True,timeout=timeout)
    print("Saved:",base,flush=True)
    if not a.no_play:audition(base,a.labels)
    return 0
if __name__=="__main__":
    raise SystemExit(main())
