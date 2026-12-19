#!/usr/bin/env python3
"""Second-round VoxCPM2 voice auditions; no application or learner changes."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import sys
import time
import traceback

from voxcpm2_benchmark import setup, save, OUT, announce, play, write_json

# Descriptions are experimental conditioning, not guaranteed speaker IDs.
PROFILES = {
    "01-peer": "Male, late twenties, medium pitch, clear resonant but light timbre, informal friendly conversation, subtle smile, natural pauses, no radio announcer voice.",
    "02-soft": "Male, early thirties, soft smooth mid-range voice, gentle warmth, relaxed and clear, ordinary conversational delivery, not breathy or whispering.",
    "03-bright": "Male, young adult, medium-high pitch, bright articulate voice, lively but never exaggerated, natural friendly everyday conversation.",
    "04-grounded": "Male, early thirties, medium-low pitch, grounded and reassuring, clear voiced consonants, natural conversational rhythm, not theatrical.",
    "05-casual": "Male, late twenties, casual approachable speaking voice, medium pitch, slightly playful, authentic spontaneous dialogue, not a narrator.",
    "06-mentor": "Male, thirties, warm balanced timbre, patient but energetic, conversational and attentive, natural sentence melody without exaggerated emphasis.",
    "07-clean": "Male, young adult, clean smooth mid-range timbre, articulate and natural, little vocal fry, relaxed American English and fluent native-sounding Russian.",
    "08-mellow": "Male, thirties, mellow rounded mid-low voice, gentle and steady, natural everyday speech, not solemn, not a broadcaster.",
    "09-lively": "Male, young adult, expressive but understated, warm mid-range voice, natural lively conversational melody, clear relaxed pronunciation.",
    "10-neutral": "Male, early thirties, neutral medium pitch, direct friendly conversation, natural pacing and clear articulation, not a presenter.",
    "11-warm-female": "Female, late twenties, warm mid-range speaking voice, natural relaxed conversational rhythm, clear articulation, not a narrator.",
    "12-calm-female": "Female, early thirties, gentle clear voice, medium pitch, friendly and attentive, natural everyday conversation.",
}
# Same bilingual enrollment sample for all candidates. Its actual content must
# be checked by ear; it is not supplied as a verified reference transcript.
ENROLL = "Привет! Рад тебя видеть. Давай немного поговорим. Hey, it's good to see you. Let's take our time and enjoy the conversation."
TESTS = [
    ("01-ru", "Привет! Как твоё самочувствие сегодня? Не переживай, если что-то не получается. Давай попробуем ещё раз."),
    ("02-en", "Hey! How are you doing today? Take your time. There's no need to rush. What would you say in this situation?"),
    ("03-mixed", "Отлично! Сегодня мы начнём с того места, где остановились. Послушай: Hi, my name is Alex. А теперь скажи: Nice to meet you."),
    ("04-stress", "Давай разберёмся. Позвонить, звонит, облегчить. А теперь послушай: ship, sheep, think, this, three, world, comfortable."),
]

def synth(mx, model, text, seed, steps, reference=None, instruction=None):
    import numpy as np
    mx.random.seed(seed)
    opts = {"text":text, "inference_timesteps":steps, "cfg_value":2.0}
    if reference is not None: opts["ref_audio"] = str(reference)
    if instruction is not None: opts["instruct"] = instruction
    start=time.perf_counter()
    parts=[]; rate=None
    for result in model.generate(**opts):
        audio=np.asarray(result.audio,dtype=np.float32).reshape(-1).copy()
        if not audio.size: continue
        if not np.all(np.isfinite(audio)): raise ValueError("Nonfinite audio")
        if rate is not None and rate != result.sample_rate: raise ValueError("Sample rate changed")
        rate=int(result.sample_rate); parts.append(audio)
    mx.synchronize()
    elapsed=time.perf_counter()-start
    if not parts or not rate: raise ValueError("No audio")
    audio=np.concatenate(parts)
    if not np.max(np.abs(audio))>0: raise ValueError("Silent output")
    return audio,rate,{"generation_s":elapsed,"duration_s":len(audio)/rate,"rtf":elapsed/(len(audio)/rate)}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode",choices=("generate","play","list","quality"))
    p.add_argument("--output",type=Path,default=OUT/"catalog-v2")
    p.add_argument("--variant",choices=("4bit","8bit","bf16"),default="8bit")
    p.add_argument("--only",nargs="+",help="Candidate IDs, e.g. 01-peer-s42")
    p.add_argument("--seeds",nargs="+",type=int,default=[42])
    p.add_argument("--steps",type=int,default=7)
    p.add_argument("--no-play",action="store_true")
    p.add_argument("--include-female",action="store_true")
    p.add_argument("--reference",type=Path,help="Existing candidate reference for quality comparisons")
    a=p.parse_args()
    if not 1<=a.steps<=30 or len(a.seeds)>8 or any(not 0<=s<2**31 for s in a.seeds):
        p.error("Invalid steps or seeds")
    root=a.output.expanduser().resolve()/a.variant
    if a.mode=="list":
        for name,description in PROFILES.items(): print(name,description)
        return 0
    if platform.system()!="Darwin" or platform.machine()!="arm64":
        p.error("Requires Apple Silicon macOS")
    root.mkdir(parents=True,exist_ok=True)
    if a.mode=="play":
        files=sorted(root.glob("*/*-listen.wav"))
        files=[x for x in files if not a.only or x.parent.name in a.only]
        if not files: p.error("No saved listening files")
        last=None
        for path in files:
            if path.parent.name!=last:
                last=path.parent.name; announce(last)
            play(path);time.sleep(.6)
        return 0
    if a.mode=="quality":
        if a.reference is None or not a.reference.expanduser().is_file():
            p.error("quality requires --reference WAV")
        ref=a.reference.expanduser().resolve()
        mx,model,meta=setup(a.variant)
        rows=[]
        for steps in (3,5,7,10):
            if not a.no_play: announce(f"{steps} steps")
            for label,text in TESTS:
                audio,rate,metrics=synth(mx,model,text,42,steps,reference=ref)
                path=root/"quality"/f"{steps:02d}-{label}-listen.wav"
                save(path,audio,rate)
                rows.append(dict(metrics,steps=steps,label=label))
                write_json(root/"quality.json",{"metadata":meta,"reference":str(ref),"rows":rows})
                print(steps,label,metrics,flush=True)
                if not a.no_play: play(path)
        return 0
    choices={}
    for name,description in PROFILES.items():
        if name.startswith(("11-","12-")) and not a.include_female and not a.only: continue
        for seed in dict.fromkeys(a.seeds):
            candidate=f"{name}-s{seed}"
            if not a.only or candidate in a.only:
                choices[candidate]=(description,seed)
    if not choices: p.error("No selected candidate IDs; use --seeds to match the ID")
    if a.only and set(a.only)!=set(choices): p.error("Unknown or unmatched candidate ID")
    mx,model,meta=setup(a.variant)
    report_file=root/"catalog.json"
    previous=json.loads(report_file.read_text()) if report_file.is_file() else {}
    report={"metadata":meta,"candidates":previous.get("candidates",{})}
    failures=0
    for name,(description,seed) in choices.items():
        directory=root/name
        directory.mkdir(exist_ok=True)
        record={"description":description,"seed":seed,"steps":a.steps,"tests":[]}
        report["candidates"][name]=record
        try:
            print("\nGenerating",name,flush=True)
            audio,rate,metrics=synth(mx,model,ENROLL,seed,a.steps,instruction=description)
            # Store a normalized PCM16 reference rather than a float-only WAV.
            # The exact same clip is used in each subsequent language.
            ref=directory/"reference.wav"
            save(ref,audio,rate)
            record.update(enrollment=metrics,reference=str(ref),
                          reference_sha256=hashlib.sha256(ref.read_bytes()).hexdigest())
            if not a.no_play: announce(name)
            for label,text in TESTS:
                audio,rate,metrics=synth(mx,model,text,seed,a.steps,reference=ref)
                path=directory/(label+"-listen.wav")
                save(path,audio,rate)
                record["tests"].append(dict(metrics,label=label,text=text))
                print(label, f"{metrics['generation_s']:.2f}s RTF {metrics['rtf']:.3f}",flush=True)
                write_json(report_file,report)
                if not a.no_play: play(path);time.sleep(.6)
            record["status"]="ok"
        except Exception as exc:
            failures+=1
            record.update(status="error",error=str(exc))
            traceback.print_exc()
        finally: write_json(report_file,report)
    print("Catalog:",root)
    return int(bool(failures))

if __name__=="__main__":
    try: raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nStopped; saved audio remains.",file=sys.stderr)
        raise SystemExit(130)
