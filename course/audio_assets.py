"""Private recording queue and offline WAV asset verification; never promotes course gates."""
import argparse
import hashlib
import json
from pathlib import Path
import wave
import struct
import math
import re

if __package__:
    from .validate import validate, read
    from .a0_nontext_recovery import recording_jobs as recovery_recording_jobs
else:
    from validate import validate, read
    from a0_nontext_recovery import recording_jobs as recovery_recording_jobs

ROOT = Path(__file__).resolve().parent
REVIEW_CHECKS = {"script_fidelity","speech_clarity","intended_prosody","speaker_distinction","variety_and_tempo","no_answer_leakage","rights_verified"}

def digest(raw):
    return hashlib.sha256(raw).hexdigest()

def canonical(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",",":")).encode("utf-8")

def recording_queue(root=ROOT):
    root = Path(root).resolve()
    errors, _ = validate(root)
    if errors:
        raise ValueError("Invalid course: " + "; ".join(errors))
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    jobs = []
    for entry in manifest["audio_scoring"]:
        data = json.loads(read(root, entry["path"]).read_text(encoding="utf-8"))
        for script in data["scripts"]:
            jobs.append({"clip_id":script["clip_id"],"level":entry["level"],"task_id":script["task_id"],
                         "segments":script["segments"],"source_kind":"audio_unit","required_review_checks":sorted(REVIEW_CHECKS)})
    for entry in manifest["skill_scoring"]:
        data = json.loads(read(root, entry["path"]).read_text(encoding="utf-8"))
        for ctx in data["contexts"]:
            if ctx["kind"] != "audio_script":
                continue
            oid = ctx["material_id"].removeprefix("material.").removesuffix(".case")
            jobs.append({"clip_id":f"clip.{oid}.integrated","level":entry["level"],"task_id":f"task.{oid}.case.1",
                         "segments":[{"speaker":"A","text":ctx["content"],"direction":"Ясная естественная речь соответствующего уровня."}],
                         "source_kind":"integrated","required_review_checks":sorted(REVIEW_CHECKS)})
    # Exam scripts are separate from practice, with independent identifiers.
    for entry in manifest.get("assessment_scoring", []):
        data = json.loads(read(root, entry["path"]).read_text(encoding="utf-8"))
        aid = entry["assessment_id"]
        form_entry = next(x for x in manifest["assessments"] if x["id"] == aid)
        form = json.loads(read(root, form_entry["path"]).read_text(encoding="utf-8"))
        tasks = {t["id"]: t for t in form["tasks"]}
        for key in data["keys"]:
            if not key["segments"]:
                continue
            task = tasks[key["task_id"]]
            jobs.append({"clip_id":task["clip_id"],"level":form["level"],"task_id":task["id"],
                         "segments":key["segments"],"source_kind":"assessment","required_review_checks":sorted(REVIEW_CHECKS)})
    # Separate supplemental check recordings from both practice and exam forms.
    for entry in manifest["checkpoint_banks"]:
        public = json.loads(read(root, entry["path"]).read_text(encoding="utf-8"))
        private = json.loads(read(root, entry["scoring_path"]).read_text(encoding="utf-8"))
        tasks = {t["id"]: t for t in public["tasks"]}
        for key in private["keys"]:
            if key["segments"]:
                t = tasks[key["task_id"]]
                jobs.append({"clip_id":t["clip_id"],"level":entry["level"],"task_id":t["id"],
                             "segments":key["segments"],"source_kind":"checkpoint","required_review_checks":sorted(REVIEW_CHECKS)})
    entry=manifest["remaining_delayed"]
    public=json.loads(read(root,entry["path"]).read_bytes())
    private=json.loads(read(root,entry["scoring_path"]).read_bytes())
    tasks={t["id"]:t for t in public["tasks"]}
    for key in private["keys"]:
        if key["segments"]:
            t=tasks[key["task_id"]]
            jobs.append({"clip_id":t["clip_id"],"level":t["outcome_id"].split(".")[1].upper(),"task_id":t["id"],
                         "segments":key["segments"],"source_kind":"delayed","required_review_checks":sorted(REVIEW_CHECKS)})
    def signature(segments):
        return tuple(re.findall(r"\w+"," ".join(seg["text"] for seg in segments).casefold()))
    a0_scripts={signature(j["segments"]) for j in jobs if j["level"]=="A0"}
    for job in recovery_recording_jobs(root):
        sig=signature(job["segments"])
        if not sig or sig in a0_scripts:
            raise ValueError("Reserve repeats an existing A0 recording script")
        a0_scripts.add(sig)
        jobs.append({**job,"level":"A0","source_kind":"recovery","required_review_checks":sorted(REVIEW_CHECKS)})
    if len({j["clip_id"] for j in jobs}) != len(jobs):
        raise ValueError("Duplicate recording job")
    for j in jobs:
        j["script_sha256"] = digest(canonical(j))
    return {"schema_version":1,"course_version":manifest["version"],"status":"private_recording_queue","jobs":jobs,
            "warning":"Contains transcripts and recording directions. Do not send to learner. Script availability is not audio availability."}

def practice_phase_jobs(root,queue,phase_id):
    """Select practice recordings only; independent diagnostics stay private."""
    root=Path(root).resolve()
    phases=json.loads((root/"trajectory.json").read_bytes())["levels"]
    matches=[(level,p) for level,items in phases.items() for p in items if p["id"]==phase_id]
    if len(matches)!=1:
        raise ValueError("Unknown practice phase")
    level,phase=matches[0]
    prefixes=tuple("task."+oid+"." for oid in phase["outcomes"])
    return [j for j in queue["jobs"] if j["level"]==level
            and j["source_kind"] in ("audio_unit","integrated") and j["task_id"].startswith(prefixes)]

def inspect_wave(path):
    with wave.open(str(path), "rb") as wav:
        rate, frames, channels, width = wav.getframerate(), wav.getnframes(), wav.getnchannels(), wav.getsampwidth()
        if channels != 1 or width != 2 or not 16000 <= rate <= 48000 or frames <= 0 or wav.getcomptype() != "NONE":
            raise ValueError("Expected mono PCM16 WAV, 16–48 kHz, nonempty")
        if frames / rate > 1200:
            raise ValueError("Recording exceeds 20-minute verification bound")
        raw = wav.readframes(frames)
        if len(raw) != frames * 2:
            raise ValueError("Truncated WAV")
        samples = (x[0] for x in struct.iter_unpack("<h", raw))
        peak, sum_sq, saturated = 0, 0, 0
        for sample in samples:
            peak = max(peak, abs(sample))
            sum_sq += sample * sample
            saturated += abs(sample) >= 32767
        rms = math.sqrt(sum_sq / frames)
        if rms < 8 or peak < 64 or saturated / frames > 0.001:
            raise ValueError("Silent/near-silent or excessively clipped recording")
        return {"duration_s":round(frames/rate,3),"sample_rate":rate,"peak":peak,"rms":round(rms,1),
                "saturated_fraction":round(saturated/frames,6)}

def inspect_candidate_file(job,item,asset_root):
    """Check exact current script, contained path, actual bytes and PCM only."""
    if item["script_sha256"] != job["script_sha256"]:
        raise ValueError("Script changed; re-record/review required")
    root=Path(asset_root).resolve()
    path=(root/item["path"]).resolve()
    if not path.is_relative_to(root) or path.suffix.lower()!=".wav":
        raise ValueError("Unsafe or non-WAV asset path")
    if digest(path.read_bytes())!=item["sha256"]:
        raise ValueError("Asset hash mismatch")
    return path,inspect_wave(path)


def verify_assets(root, asset_root, index):
    queue = recording_queue(root)
    expected = {job["clip_id"]:job for job in queue["jobs"]}
    if (not isinstance(index,dict) or index.get("schema_version")!=1
            or index.get("course_version")!=queue["course_version"] or not isinstance(index.get("assets"),list)):
        raise ValueError("Asset index course/schema version mismatch")
    asset_root = Path(asset_root).resolve()
    reviewed, seen, errors = [], set(), []
    for item in index["assets"]:
        cid=item.get("clip_id") if isinstance(item,dict) else None
        try:
            if not isinstance(cid,str) or cid not in expected or cid in seen:
                raise ValueError("Unknown or duplicate clip ID")
            seen.add(cid)
            job = expected[cid]
            path,metrics=inspect_candidate_file(job,item,asset_root)
            if item["source_kind"] not in ("human_recording","offline_tts"):
                raise ValueError("Unsupported recording source")
            if not all(isinstance(item.get(k),str) and item[k].strip() for k in ("source","license","settings")):
                raise ValueError("Missing source, license or recording settings")
            speakers = {s["speaker"] for s in job["segments"]}
            voices = item["voices"]
            if not isinstance(voices,dict) or set(voices)!=speakers or not all(isinstance(v,str) and v.strip() for v in voices.values()) or len(set(voices.values())) != len(speakers):
                raise ValueError("Missing or repeated speaker voice")
            review = item["review"]
            if not isinstance(review,dict) or not isinstance(review.get("checks"),dict) or review.get("status")!="passed" or not all(isinstance(review.get(k),str) and review[k].strip() for k in ("reviewer","review_date","notes")) or set(review["checks"]) != REVIEW_CHECKS or not all(v is True for v in review["checks"].values()):
                raise ValueError("Human review incomplete")
            reviewed.append({"clip_id":cid,**metrics})
        except (OSError,ValueError,TypeError,KeyError,wave.Error,EOFError) as exc:
            errors.append(f"{cid}: {exc}")
    return {"planned":len(expected),"verified_metadata_and_wave":len(reviewed),"missing":sorted(set(expected)-seen),
            "errors":errors,"assets":reviewed,
            "warning":"Checks file integrity, basic signal and declared review metadata only. Cannot independently verify naturalness, content, speaker identity, rights or reviewer truthfulness. Does not promote any course gate."}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=ROOT)
    sub = parser.add_subparsers(dest="command",required=True)
    export = sub.add_parser("queue")
    export.add_argument("--output",type=Path,required=True)
    verify = sub.add_parser("verify")
    verify.add_argument("--asset-root",type=Path,required=True)
    verify.add_argument("--index",type=Path,required=True)
    args = parser.parse_args()
    if args.command == "queue":
        if args.output.resolve().is_relative_to(args.root.resolve()):
            parser.error("Keep private recording queue outside course package")
        args.output.write_text(json.dumps(recording_queue(args.root),ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        return 0
    report = verify_assets(args.root,args.asset_root,json.loads(args.index.read_text(encoding="utf-8")))
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return 1 if report["errors"] or report["missing"] else 0

if __name__ == "__main__":
    raise SystemExit(main())
