#!/usr/bin/env python3
"""Replay previously generated WAVs to isolate synthesis from audio output.

No MLX inference, no downloads. The exact same PCM samples are played with
macOS afplay and the revised live PortAudio output. A silent 250ms device
tail is added by Playback, not to the underlying source file.
"""
import argparse
from pathlib import Path
import subprocess
import time
from voxcpm2_benchmark import OUT
from voxcpm2_runtime_validation import Playback

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run",type=Path,help="Existing playback run directory; defaults to latest")
    p.add_argument("--labels",nargs="+",default=["short","ru","en","mixed"])
    p.add_argument("--afplay-only",action="store_true")
    a=p.parse_args()
    base=OUT/"runtime-v1"/"playback"
    if a.run is None:
        runs=sorted(x for x in base.iterdir() if x.is_dir()) if base.is_dir() else []
        if not runs: p.error("No existing playback run")
        a.run=runs[-1]
    root=a.run.expanduser().resolve()
    print("Source:",root,flush=True)
    import soundfile as sf
    import numpy as np
    played=0
    for voice in ("daniel-friendly","puck"):
        for label in a.labels:
            for path in sorted(root.glob(f"*/{voice}/{label}.wav")):
                print(f"\n{path.parent.parent.name} {voice} {label}: A = saved WAV / afplay",flush=True)
                subprocess.run(["afplay",str(path)],check=True)
                time.sleep(.5)
                if not a.afplay_only:
                    print("B = identical PCM samples / revised PortAudio",flush=True)
                    audio,rate=sf.read(path,dtype="float32")
                    if audio.ndim!=1: raise ValueError("Expected mono WAV")
                    player=Playback(rate,time.perf_counter())
                    try:
                        player.put(np.ascontiguousarray(audio))
                        row=player.finish(len(audio)/rate+15)
                        assert row["output_frames"]==len(audio),row
                        print(row,flush=True)
                    finally: player.close()
                    time.sleep(.5)
                played+=1
    if not played: p.error("No matching saved WAVs in this run")
    print("A/B comparison complete; no files modified.")
if __name__=="__main__":
    main()
