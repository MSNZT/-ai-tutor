"""Optional Mac MLX adapter for the independent course audio renderer.

Example: HF_HUB_OFFLINE=1 uv run python scripts/render_course_audio.py
  --output data/course_audio --clip clip.en.a0.listening.01.o01.1

No download, no automatic approval, no V1 runtime change.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from course.audio_assets import recording_queue,digest,practice_phase_jobs
from course.audio_render import build_recipe,render_candidate,update_index

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--clip",action="append",default=[])
    p.add_argument("--level",choices=("A0","A1","A2","B1","B2","C1"))
    p.add_argument("--practice-phase",help="Practice recordings only; excludes all exam/diagnostic recordings")
    p.add_argument("--all",action="store_true",help="Explicitly render all selected jobs")
    p.add_argument("--voice-a",default="daniel")
    p.add_argument("--voice-b",default="emma")
    p.add_argument("--voice-c",default="oliver")
    p.add_argument("--steps",type=int,default=7)
    p.add_argument("--cfg",type=float,default=2.0)
    p.add_argument("--gap-ms",type=int,default=350)
    p.add_argument("--overrides",type=Path,help="Private JSON map clip_id -> instructions (one English instruction per segment), voices and gap_ms")
    p.add_argument("--license-note",default="Local project TTS candidate; model and reference voice rights not yet reviewed for distribution")
    p.add_argument("--list",action="store_true")
    args=p.parse_args()
    queue=recording_queue(ROOT/"course")
    selected=practice_phase_jobs(ROOT/"course",queue,args.practice_phase) if args.practice_phase else queue["jobs"]
    jobs=[j for j in selected if (not args.clip or j["clip_id"] in args.clip) and (not args.level or j["level"]==args.level)]
    if not jobs or set(args.clip)-{j["clip_id"] for j in jobs}:
        p.error("Unknown clip or no matching jobs")
    if args.list:
        for j in jobs:
            print(j["clip_id"],j["level"],j["source_kind"],len(j["segments"]))
        return 0
    if not args.clip and not args.all:
        p.error("Choose --clip or explicitly --all")
    if not 1<=args.steps<=100 or not 0<args.cfg<=20:
        p.error("Invalid model settings")
    output=args.output.resolve()
    if output.is_relative_to(ROOT/"course"):
        p.error("Keep private render assets outside course package")
    # Set before importing Hugging Face / MLX packages.
    os.environ["HF_HUB_OFFLINE"]="1"
    os.environ["TRANSFORMERS_OFFLINE"]="1"
    from huggingface_hub import snapshot_download
    from mlx_audio.tts.utils import load_model
    from ai_tutor.config import TTS_MODEL,Config
    from ai_tutor.audio.processing import pcm16,resample
    import numpy as np
    from importlib.metadata import version
    model_path=Path(snapshot_download(repo_id=TTS_MODEL,local_files_only=True))
    revision=model_path.name
    model=load_model(str(model_path))
    config=Config()
    default_voices={"A":args.voice_a,"B":args.voice_b,"C":args.voice_c}
    from course.render_directions import a0_directions
    defaults=a0_directions(ROOT/"course",queue)
    overrides=json.loads(args.overrides.read_text(encoding="utf-8")) if args.overrides else {}
    if not isinstance(overrides,dict) or set(overrides)-{j["clip_id"] for j in queue["jobs"]}:
        raise ValueError("Unknown render override clip")
    output.mkdir(parents=True,exist_ok=True)
    index_path=output/"index.json"
    index=json.loads(index_path.read_text(encoding="utf-8")) if index_path.exists() else {"schema_version":1,"course_version":queue["course_version"],"assets":[]}
    if index.get("course_version")!=queue["course_version"]:
        raise ValueError("Existing index belongs to another course revision")
    refs={}
    def ref(name):
        if not name or Path(name).name!=name or name in (".",".."):
            raise ValueError("Invalid voice name")
        path=config.voices/f"{name}.wav"
        refs[name]=path
        return {"name":name,"sha256":digest(path.read_bytes())}
    def synth(text,voice,instruction,rate):
        chunks=[]
        for result in model.generate(text=text,ref_audio=str(refs[voice]),inference_timesteps=args.steps,cfg_value=args.cfg,instruct=instruction):
            audio=np.asarray(result.audio,dtype=np.float32).reshape(-1)
            if audio.size:
                if not np.all(np.isfinite(audio)):
                    raise ValueError("Non-finite generated audio")
                chunks.append(resample(audio,int(result.sample_rate),rate))
        if not chunks:
            raise ValueError("Empty TTS result")
        return pcm16(np.concatenate(chunks)).tobytes()
    for j in jobs:
        override={**defaults.get(j["clip_id"],{}),**overrides.get(j["clip_id"],{})}
        speakers={s["speaker"] for s in j["segments"]}
        selected={**default_voices,**override.get("voices",{})}
        voices={s:ref(selected[s]) for s in sorted(speakers)}
        # Default is a candidate, not an assertion that all acoustic directions
        # are met. Explicit English overrides are needed for prosodic contrasts.
        style="Speak clearly and naturally at a slow conversational pace." if j["level"] in ("A0","A1") else "Speak naturally at a normal conversational pace."
        instructions=override.get("instructions",[style]*len(j["segments"]))
        recipe=build_recipe(j,model=TTS_MODEL,revision=revision,
                            settings={"steps":args.steps,"cfg":args.cfg,"mlx_audio":version("mlx-audio"),"mlx":version("mlx")},
                            voices=voices,instructions=instructions,gap_ms=override.get("gap_ms",args.gap_ms))
        candidate=render_candidate(j,recipe,output,synth,license_note=args.license_note)
        update_index(index,queue["course_version"],candidate)
        with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=output,delete=False) as f:
            json.dump(index,f,ensure_ascii=False,indent=2)
            temp=Path(f.name)
        os.replace(temp,index_path)
        print(j["clip_id"],"candidate saved; no approval")
    return 0

if __name__=="__main__":
    raise SystemExit(main())
