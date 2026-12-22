"""Private A0 recording direction candidates, never a proof of acoustic fidelity."""
import json
from pathlib import Path

def a0_directions(root,queue):
    data=json.loads((Path(root)/"authoring"/"audio_render"/"a0.json").read_bytes())
    if set(data)!={"schema_version","level","status","clips"} or data["schema_version"]!=1 or data["level"]!="A0" or data["status"]!="candidate_render_instructions":
        raise ValueError("Invalid A0 render direction schema")
    jobs={j["clip_id"]:j for j in queue["jobs"] if j["level"]=="A0"}
    clips=data["clips"]
    base_jobs={cid:j for cid,j in jobs.items() if j["source_kind"]!="recovery"}
    if set(clips)!=set(base_jobs):
        raise ValueError("A0 render directions must cover exactly the current A0 jobs")
    # Reserve scripts already include private per-segment directions. Keep
    # old recipes and reviewed asset hashes byte-for-byte unchanged.
    clips={**clips,**{cid:{"instructions":[seg["direction"] for seg in j["segments"]],
                           "gap_ms":900 if len(j["segments"])>1 else 350}
                    for cid,j in jobs.items() if j["source_kind"]=="recovery"}}
    for cid,row in clips.items():
        if set(row)-{"instructions","gap_ms"} or not isinstance(row.get("instructions"),list) or len(row["instructions"])!=len(jobs[cid]["segments"]) or not all(isinstance(s,str) and s.strip() for s in row["instructions"]):
            raise ValueError("Invalid segment instructions: "+cid)
        if "gap_ms" in row and (type(row["gap_ms"]) is not int or not 0<=row["gap_ms"]<=3000):
            raise ValueError("Invalid segment gap: "+cid)
    return clips
