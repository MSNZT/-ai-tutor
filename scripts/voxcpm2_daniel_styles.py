#!/usr/bin/env python3
"""Compare Daniel's original timbre with controllable cloning styles."""
import argparse
from pathlib import Path
import time
from voxcpm2_benchmark import refs, ROOT, OUT, setup, save, announce, play, write_json
from voxcpm2_voice_catalog import synth, TESTS

STYLES = {
    "original": None,
    "soft": "Same speaker, speak gently with relaxed vocal effort, a smooth clear modal voice, no whisper or breathiness, natural everyday conversation.",
    "friendly": "Same speaker, a relaxed friendly conversation with a slight smile, light and clear vocal tone, natural spontaneous intonation, no announcer delivery.",
    "clean": "Same speaker, smooth clear modal phonation, relaxed throat, no rasp or vocal fry, no exaggerated bass, natural conversational speech.",
    "natural": "Same speaker, relaxed informal one-to-one conversation, ordinary speaking voice, moderate energy, no dramatic projection, no announcer or studio narration style.",
}
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--voice-root",type=Path,default=ROOT)
    p.add_argument("--reference",type=Path)
    p.add_argument("--variant",choices=("4bit","8bit"),default="8bit")
    p.add_argument("--steps",type=int,default=7)
    p.add_argument("--only",nargs="+",choices=STYLES,default=list(STYLES))
    p.add_argument("--play-only",action="store_true")
    a=p.parse_args()
    out=OUT/"daniel-styles"/a.variant
    if a.play_only:
        for name in a.only:
            announce(name)
            for label,_ in TESTS:
                path=out/name/(label+".wav")
                if path.is_file(): play(path);time.sleep(.6)
        return
    ref=a.reference or refs(a.voice_root).get("daniel")
    if not ref or not ref.is_file(): p.error("Daniel reference WAV not found")
    mx,model,meta=setup(a.variant)
    out.mkdir(parents=True,exist_ok=True)
    report={"metadata":meta,"reference":str(ref),"steps":a.steps,"styles":{}}
    for name in a.only:
        announce(name)
        style=STYLES[name]
        rows=[]
        report["styles"][name]={"instruction":style,"rows":rows}
        for label,text in TESTS:
            audio,rate,m=synth(mx,model,text,42,a.steps,reference=ref,instruction=style)
            path=out/name/(label+".wav")
            save(path,audio,rate)
            rows.append(dict(m,label=label,text=text))
            write_json(out/"metrics.json",report)
            print(name,label,m,flush=True)
            play(path);time.sleep(.6)
    print("Saved:",out)
if __name__=="__main__":
    main()
