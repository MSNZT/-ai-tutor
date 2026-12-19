"""Local listening-only audition via the installed MLX Audio CLI.

Each case uses a fresh process, so elapsed time includes model load. Do not
interpret it as warm latency or pronunciation scoring. No learner data.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import tempfile
import wave

ROOT=Path(__file__).resolve().parents[1]
MODELS={
    "chatterbox":"mlx-community/chatterbox-multilingual-v3",
    "moss":"mlx-community/MOSS-TTS-Nano-100M",
}

def cases():
    data=json.loads((ROOT/"course"/"authoring"/"tts_audition.json").read_text(encoding="utf-8"))
    return data["cases"]

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model",choices=MODELS,default="chatterbox")
    parser.add_argument("--ref-audio",type=Path)
    parser.add_argument("--output",type=Path)
    parser.add_argument("--case",action="append",default=[])
    parser.add_argument("--list",action="store_true")
    parser.add_argument("--allow-download",action="store_true",help="Allow model/tokenizer download from Hugging Face")
    parser.add_argument("--timeout",type=int,default=180)
    args=parser.parse_args()
    selected=[c for c in cases() if not args.case or c["id"] in args.case]
    if not selected or set(args.case)-{c["id"] for c in selected}:
        parser.error("Unknown case")
    if args.list:
        print(json.dumps(selected,ensure_ascii=False,indent=2))
        return 0
    if not args.ref_audio or not args.ref_audio.is_file() or not args.output:
        parser.error("--ref-audio and --output are required for synthesis")
    if args.timeout<1:
        parser.error("Positive timeout required")
    # Keep generated audio outside the tracked project tree. Use an owned or
    # authorized voice reference, never a learner recording by default.
    ref=args.ref_audio.resolve()
    out=args.output.resolve()
    if out==ROOT or ROOT in out.parents:
        parser.error("Choose an output directory outside the repo, e.g. /tmp/tutor-tts-chatterbox")
    out.mkdir(parents=True,exist_ok=False)
    env=os.environ.copy()
    env["HF_HUB_DISABLE_TELEMETRY"]="1"
    if not args.allow_download:
        env.update(HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1")
    report={"model":MODELS[args.model],"mode":"cold_process_per_case","human_review":"pending","results":[]}
    for c in selected:
        started=time.perf_counter()
        row={"id":c["id"],"lang":c["lang"],"check":c["check"],"status":"failed"}
        print(c["id"],flush=True)
        try:
            with tempfile.TemporaryDirectory(prefix="tts-audition-") as tmp:
                cmd=[sys.executable,"-m","mlx_audio.tts.generate","--model",MODELS[args.model],
                     "--text",c["text"],"--ref_audio",str(ref)]
                # Chatterbox supports explicit language conditioning. Mixed
                # passages deliberately probe auto detection; do not silently
                # split or substitute a different test.
                if args.model=="chatterbox" and c["lang"]!="auto":
                    cmd.extend(["--lang_code",c["lang"]])
                r=subprocess.run(cmd,cwd=tmp,env=env,capture_output=True,text=True,timeout=args.timeout)
                if r.returncode:
                    row["error"]="generator_exit_"+str(r.returncode)
                else:
                    wavs=sorted(Path(tmp).rglob("*.wav"))
                    if len(wavs)!=1:
                        raise ValueError("Expected one WAV; check installed CLI output contract")
                    raw=wavs[0].read_bytes()
                    with wave.open(str(wavs[0]),"rb") as wav:
                        frames,rate=wav.getnframes(),wav.getframerate()
                        if not frames or not rate:
                            raise ValueError("Empty audio")
                        row["duration_s"]=round(frames/rate,3)
                    (out/(c["id"]+".wav")).write_bytes(raw)
                    row["status"]="rendered"
        except (OSError,ValueError,wave.Error,subprocess.TimeoutExpired) as exc:
            row["error"]=type(exc).__name__+": "+str(exc)[:160]
        row["cold_elapsed_s"]=round(time.perf_counter()-started,3)
        report["results"].append(row)
        (out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    return 0 if all(r["status"]=="rendered" for r in report["results"]) else 1

if __name__=="__main__":
    raise SystemExit(main())
