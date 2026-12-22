"""Render local Supertonic A0 WAV candidates. No approval or learner exposure."""
import argparse
from importlib.metadata import version
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/"src"))
from course.a0_audio_plan import plans,select_jobs,segment_renderer,SCOPES
from course.audio_assets import recording_queue,canonical,digest
from course.audio_render import build_recipe,render_candidate,update_index
from course.audio_review import atomic_json

DEFAULT=ROOT/"data/course-audio-a0"
LICENSE_NOTE="Local Supertonic candidate; model, voice and usage rights require human review."
VOICE_IDS={"A":"M1","B":"F1","C":"M2"}

def voice_identity(package_version,preset):
    # Identity of the installed engine/preset, NOT a hash of weights/style.
    # The actual waveform SHA is pinned and manually reviewed separately.
    return {"name":preset,"sha256":digest(canonical(["supertonic-3",package_version,preset]))}

class LocalRenderer:
    def __init__(self):
        # Same adapter as the actual tutor; no alternate model or service.
        from ai_tutor.inference.supertonic_tts import SupertonicTTS
        self.backend=SupertonicTTS("M1",stress=False)
        self.backend.set_speed(.95)
        self.rate=int(self.backend.engine.sample_rate)
        if not 16000<=self.rate<=48000:
            raise ValueError("Unsupported Supertonic sample rate")

    def __call__(self,text,voice,rate):
        import numpy as np
        if rate!=self.rate:
            raise ValueError("Unexpected render rate")
        self.backend.set_voice(voice)
        chunks=[]
        for samples,current in self.backend.stream(text,language="en"):
            if current!=rate:
                raise ValueError("Supertonic native rate changed")
            x=np.asarray(samples,dtype=np.float32).reshape(-1)
            if not np.all(np.isfinite(x)) or (x.size and float(np.max(np.abs(x)))>1):
                raise ValueError("Invalid Supertonic signal")
            if x.size:
                chunks.append(x)
        if not chunks:
            raise ValueError("Empty Supertonic response")
        x=np.concatenate(chunks)
        if (len(x)>60*rate or float(np.max(np.abs(x)))<64/32767
                or float(np.sqrt(np.mean(x*x)))<8/32767):
            raise ValueError("Silent or oversized Supertonic response")
        return np.rint(x*32767).astype("<i2").tobytes()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=DEFAULT)
    parser.add_argument("--scope",choices=SCOPES,default="practice")
    parser.add_argument("--clip",action="append",default=[])
    parser.add_argument("--all",action="store_true",help="Render all clips in selected scope")
    parser.add_argument("--list",action="store_true",help="List IDs without model initialization")
    parser.add_argument("--render-tag",default="v1",help="Change explicitly after a model/preset change or failed review")
    args=parser.parse_args()
    if not args.render_tag.strip() or len(args.render_tag)>80:
        parser.error("Invalid render tag")
    queue=recording_queue(ROOT/"course")
    plan=plans(ROOT/"course",queue)
    jobs=select_jobs(queue,args.scope,args.clip)
    if args.list:
        for j in jobs:
            print(j["clip_id"],j["source_kind"])
        return 0
    if not args.all and not args.clip:
        parser.error("Choose --clip or explicitly --all")
    output=args.output.resolve()
    if output.is_relative_to(ROOT/"course") or output==ROOT:
        parser.error("Keep private candidate WAVs outside the course")
    index_path=output/"index.json"
    old=index_path.read_bytes() if index_path.exists() else None
    index=json.loads(old) if old is not None else {"schema_version":1,"course_version":queue["course_version"],"assets":[]}
    if (index.get("schema_version")!=1 or index.get("course_version")!=queue["course_version"]
            or not isinstance(index.get("assets"),list)):
        raise ValueError("Existing audio index belongs to another course revision")
    # Local-only HF policy, set before initializing the already installed engine.
    os.environ["HF_HUB_OFFLINE"]="1"
    os.environ["TRANSFORMERS_OFFLINE"]="1"
    package_version=version("supertonic")
    renderer=LocalRenderer()
    for job in jobs:
        cid=job["clip_id"]
        spec=plan[cid]
        voices={s:voice_identity(package_version,VOICE_IDS[s]) for s in sorted({s["speaker"] for s in job["segments"]})}
        recipe=build_recipe(job,model="supertonic-3",revision="installed-package-"+package_version,
            settings={"language":"en","speed":.95,"steps":10,"edge_trim":True,
                      "render_tag":args.render_tag,"identity_scope":"package_and_voice_ids_not_weights",
                      "directions_not_supported_by_engine":True,"segment_plan":spec["segments"]},
            voices=voices,instructions=spec["instructions"],gap_ms=spec["gap_ms"],sample_rate=renderer.rate)
        previous=next((row for row in index["assets"] if row["clip_id"]==cid),None)
        if previous is not None and previous["review"]["status"]=="passed":
            print(cid,"already reviewed; preserved",flush=True)
            continue
        if (previous is not None and previous["review"]["status"]=="failed"
                and previous["settings"]==canonical(recipe).decode("utf-8")):
            print(cid,"failed review; change --render-tag or use a human recording",flush=True)
            continue
        candidate=render_candidate(job,recipe,output,segment_renderer(job,spec,renderer),license_note=LICENSE_NOTE)
        update_index(index,queue["course_version"],candidate)
        current=index_path.read_bytes() if index_path.exists() else None
        if current!=old:
            raise ValueError("Candidate index changed; do not render while conducting review")
        atomic_json(index_path,index,replace=old is not None)
        old=index_path.read_bytes()
        print(cid,"candidate saved (not reviewed)",flush=True)
    return 0

if __name__=="__main__":
    raise SystemExit(main())
