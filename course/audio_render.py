"""Provider-neutral offline audio rendering. Outputs are candidates, never reviewed evidence."""
from pathlib import Path
import json
import os
import re
import tempfile
import wave
if __package__:
    from .audio_assets import canonical,digest,inspect_wave,REVIEW_CHECKS
else:
    from audio_assets import canonical,digest,inspect_wave,REVIEW_CHECKS

def build_recipe(job, *, model, revision, settings, voices, instructions, gap_ms=350, sample_rate=24000):
    speakers={s["speaker"] for s in job["segments"]}
    if not isinstance(model,str) or not model.strip() or not isinstance(revision,str) or not revision.strip():
        raise ValueError("Model identity and revision required")
    if type(gap_ms) is not int or not 0<=gap_ms<=3000 or type(sample_rate) is not int or not 16000<=sample_rate<=48000:
        raise ValueError("Invalid sample rate or gap")
    if set(voices)!=speakers or len({v["sha256"] for v in voices.values()})!=len(speakers):
        raise ValueError("Each speaker needs a distinct reference")
    for v in voices.values():
        if set(v)!={"name","sha256"} or not isinstance(v["name"],str) or not v["name"].strip() or not re.fullmatch("[a-f0-9]{64}",v["sha256"]):
            raise ValueError("Invalid voice identity")
    if len(instructions)!=len(job["segments"]) or not all(isinstance(s,str) and s.strip() for s in instructions):
        raise ValueError("One separate instruction per segment required")
    if not isinstance(settings,dict):
        raise ValueError("Settings must be an object")
    return {"schema_version":1,"script_sha256":job["script_sha256"],"model":model,"revision":revision,
            "settings":settings,"voices":voices,"instructions":instructions,"gap_ms":gap_ms,"sample_rate":sample_rate}

def render_candidate(job, recipe, asset_root, synthesize, *, license_note):
    """synthesize(text, voice_name, instruction, target_rate) -> mono PCM16 bytes.

    This is an offline batch boundary. No app, network, automatic review or
    transcript exposure. The adapter is responsible for faithfully rendering
    directions and preserving the text. A cached waveform is immutable.
    """
    if recipe["script_sha256"]!=job["script_sha256"]:
        raise ValueError("Recipe does not match script")
    if not isinstance(license_note,str) or not license_note.strip():
        raise ValueError("License/provenance note required")
    # Revalidate caller-supplied recipes rather than trusting serialized JSON.
    expected=build_recipe(job,model=recipe["model"],revision=recipe["revision"],settings=recipe["settings"],
                          voices=recipe["voices"],instructions=recipe["instructions"],
                          gap_ms=recipe["gap_ms"],sample_rate=recipe["sample_rate"])
    if expected!=recipe:
        raise ValueError("Invalid render recipe")
    root=Path(asset_root).resolve()
    root.mkdir(parents=True,exist_ok=True)
    cid=job["clip_id"]
    if not re.fullmatch(r"clip\.[a-z0-9.]+",cid):
        raise ValueError("Invalid clip ID")
    recipe_hash=digest(canonical(recipe))
    filename=f"{cid}.{recipe_hash}.wav"
    path=root/filename
    sidecar=root/(filename+".json")
    if path.is_symlink() or sidecar.is_symlink():
        raise ValueError("Unsafe render path")
    if path.exists() or sidecar.exists():
        if not path.is_file() or not sidecar.is_file():
            raise ValueError("Incomplete cached render; inspect before reuse")
        saved=json.loads(sidecar.read_text(encoding="utf-8"))
        if saved.get("recipe")!=recipe or saved.get("sha256")!=digest(path.read_bytes()):
            raise ValueError("Cached render integrity mismatch")
        inspect_wave(path)
    else:
        pcm=[]
        for i,segment in enumerate(job["segments"]):
            data=synthesize(segment["text"],recipe["voices"][segment["speaker"]]["name"],recipe["instructions"][i],recipe["sample_rate"])
            if not isinstance(data,bytes) or not data or len(data)%2:
                raise ValueError("Renderer must return nonempty PCM16 bytes")
            if i:
                pcm.append(b"\x00\x00"*(recipe["sample_rate"]*recipe["gap_ms"]//1000))
            pcm.append(data)
        fd,temp=tempfile.mkstemp(suffix=".wav",dir=root)
        os.close(fd)
        temp=Path(temp)
        try:
            with wave.open(str(temp),"wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(recipe["sample_rate"])
                w.writeframes(b"".join(pcm))
            inspect_wave(temp)
            saved={"recipe":recipe,"sha256":digest(temp.read_bytes())}
            # Batch renderer is intended for one writer; exclusive links avoid
            # clobbering an already-rendered artifact even under a race.
            os.link(temp,path)
            with sidecar.open("x",encoding="utf-8") as f:
                json.dump(saved,f,ensure_ascii=False,indent=2)
        finally:
            temp.unlink(missing_ok=True)
    return {"clip_id":cid,"script_sha256":job["script_sha256"],"path":filename,
            "sha256":saved["sha256"],"source_kind":"offline_tts","source":recipe["model"]+"@"+recipe["revision"],
            "license":license_note,"settings":canonical(recipe).decode("utf-8"),
            "voices":{k:v["name"]+"@"+v["sha256"] for k,v in recipe["voices"].items()},
            "review":{"status":"pending","reviewer":"","review_date":"","notes":"Generated candidate; listen and review before use.",
                      "checks":{k:False for k in sorted(REVIEW_CHECKS)}}}

def update_index(index, course_version, candidate):
    """Preserve reviewed records; changed recipes require explicit new review workflow."""
    if index.get("schema_version")!=1 or index.get("course_version")!=course_version:
        raise ValueError("Index version mismatch; migrate explicitly")
    rows=index["assets"]
    matches=[i for i,r in enumerate(rows) if r["clip_id"]==candidate["clip_id"]]
    if len(matches)>1:
        raise ValueError("Duplicate clip in asset index")
    if matches:
        i=matches[0]
        old=rows[i]
        if old.get("review",{}).get("status")=="passed":
            if any(old.get(k)!=candidate.get(k) for k in ("sha256","script_sha256","path","source","settings","license","voices")):
                raise ValueError("Refusing to overwrite reviewed asset")
            return index
        rows[i]=candidate
    else:
        rows.append(candidate)
    return index
