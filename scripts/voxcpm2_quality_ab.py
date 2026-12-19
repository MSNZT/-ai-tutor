#!/usr/bin/env python3
"""Quality-only A/B test: original voice audition vs style and splitting.

Same 4-bit checkpoint, seven steps, CFG 2, seed, original full passages,
WAV normalization and afplay. No compiled decoder, reference cache or live
playback. Do not select a faster profile until these comparisons pass.
"""
import argparse
from pathlib import Path
import re
import time
from voxcpm2_benchmark import ROOT, OUT, refs, setup, save, play, render, reference_hash
from voxcpm2_daniel_styles import STYLES
from tts_listening_benchmark import BLOCKS, write_json

PROFILES = (
    ("01-original", False, False),
    ("02-style-only", True, False),
    ("03-split-only", False, True),
    ("04-style-split", True, True),
)

def split_sentences(text):
    # The original benchmark passages contain no abbreviations ending in a
    # period; split only on sentence-final punctuation followed by whitespace.
    return re.split(r"(?<=[.!?])\s+", text)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--voice",choices=("puck","daniel"),default="puck")
    p.add_argument("--reference",type=Path)
    p.add_argument("--blocks",nargs="+",choices=[b[0] for b in BLOCKS],default=["01-ru","03-mixed"])
    p.add_argument("--no-play",action="store_true")
    a=p.parse_args()
    ref=a.reference or (Path.home()/"ai-tutor-validation/voices/puck.wav" if a.voice=="puck"
                        else refs(ROOT).get("daniel"))
    if not ref or not ref.expanduser().is_file(): p.error("Missing reference WAV")
    ref=ref.expanduser().resolve()
    directory=OUT/"quality-ab"/a.voice/time.strftime("%Y%m%d-%H%M%S")
    directory.mkdir(parents=True,exist_ok=False)
    mx,model,meta=setup("4bit")
    import numpy as np
    report={"metadata":meta,"voice":a.voice,"reference":str(ref),
            "reference_sha256":reference_hash(ref),"steps":7,"cfg":2.0,"seed":42,"rows":[]}
    for label,_,text in BLOCKS:
        if label not in a.blocks: continue
        for profile,styled,segmented in PROFILES:
            instruction=STYLES["friendly"] if styled else None
            parts=split_sentences(text) if segmented else [text]
            assert " ".join(parts)==text
            print(f"\n{label} {profile}",flush=True)
            arrays=[]; rate=None
            elapsed=0.; fragment_rows=[]
            for part in parts:
                audio,sr,row=render(mx,model,part,7,ref=ref,instruct=instruction)
                if rate is not None and rate!=sr: raise ValueError("Sample rate changed")
                rate=sr
                if arrays: arrays.append(np.zeros(round(rate*.10),dtype=np.float32))
                arrays.append(audio)
                elapsed+=row["generation_s"]
                fragment_rows.append(dict(row,text=part))
            path=directory/label/(profile+".wav")
            audio=np.concatenate(arrays)
            save(path,audio,rate)
            report["rows"].append({"label":label,"profile":profile,"instruction":instruction,
                                   "generation_s":elapsed,"duration_s":len(audio)/rate,
                                   "fragments":fragment_rows})
            write_json(directory/"metrics.json",report)
            if not a.no_play: play(path);time.sleep(.6)
    print("Saved:",directory,flush=True)

if __name__=="__main__":
    main()
