"""Private A0 recording direction candidates, never a proof of acoustic fidelity."""
import json
from pathlib import Path

def a0_directions(root,queue):
    data=json.loads((Path(root)/"authoring"/"audio_render"/"a0.json").read_bytes())
    if set(data)!={"schema_version","level","status","clips"} or data["schema_version"]!=1 or data["level"]!="A0" or data["status"]!="candidate_render_instructions":
        raise ValueError("Invalid A0 render direction schema")
    jobs={j["clip_id"]:j for j in queue["jobs"] if j["level"]=="A0"}
    clips=data["clips"]
    if set(clips)!=set(jobs):
        raise ValueError("A0 render directions must cover exactly the current A0 jobs")
    for cid,row in clips.items():
        if set(row)-{"instructions","gap_ms"} or not isinstance(row.get("instructions"),list) or len(row["instructions"])!=len(jobs[cid]["segments"]) or not all(isinstance(s,str) and s.strip() for s in row["instructions"]):
            raise ValueError("Invalid segment instructions: "+cid)
        if "gap_ms" in row and (type(row["gap_ms"]) is not int or not 0<=row["gap_ms"]<=3000):
            raise ValueError("Invalid segment gap: "+cid)
    return clips
