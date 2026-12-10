"""Supplementary draft checks, distinct from full diagnostic forms."""
import hashlib
import json
if __package__:
    from .assessment_schema import MODES as EXAM_MODES, DIMENSIONS
else:
    from assessment_schema import MODES as EXAM_MODES, DIMENSIONS

MODES={k:v for k,v in EXAM_MODES.items() if k!="dialogue_write"}
MODES.update(hear_action=["reviewed_audio","playback_log","action_response"],
             hear_say_write=["reviewed_audio","playback_log","speech_recording","acoustic_or_human_review","written_response"])
TASK_FIELDS={"id","revision","domain","outcome_id","modality","stimulus","prompt","requirements","clip_id","assistance","availability"}
KEY_FIELDS={"task_id","revision","outcome_id","criterion","dimensions","segments","role","status"}
INDEX_FIELDS={"level","path","sha256","scoring_path","scoring_sha256"}
def nonempty(x):
    return isinstance(x,str) and bool(x.strip())

def read_checked(root,entry,read,private=False):
    pathkey,hashkey=("scoring_path","scoring_sha256") if private else ("path","sha256")
    raw=read(root,entry[pathkey]).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=entry[hashkey]:
        raise ValueError(f"checkpoint hash mismatch: {entry['level']} {pathkey}")
    return json.loads(raw)

def check_checkpoints(root,manifest,objectives,read,levels):
    errors=[]
    expected={o["id"] for o in objectives.values() if "group_id" in o and not o["assessments"]}
    seen,levels_seen,ids,keys_seen=set(),set(),set(),set()
    for entry in manifest["checkpoint_banks"]:
        level=entry["level"]
        if set(entry)!=INDEX_FIELDS or level in levels_seen or level not in levels:
            errors.append("invalid/duplicate checkpoint index")
        levels_seen.add(level)
        public=read_checked(root,entry,read)
        private=read_checked(root,entry,read,private=True)
        for payload,field in ((public,"tasks"),(private,"keys")):
            if set(payload)!={"schema_version","level","status",field} or payload["schema_version"]!=1 or payload["level"]!=level or payload["status"]!="draft":
                errors.append(f"invalid checkpoint payload: {level}")
        tasks={}
        for t in public["tasks"]:
            if set(t)!=TASK_FIELDS:
                errors.append("invalid checkpoint public task fields")
                continue
            tid,oid,domain,mode=t["id"],t["outcome_id"],t["domain"],t["modality"]
            target=objectives.get(oid,{})
            if tid in ids or oid in seen or oid not in expected or tid!=f"checkpoint.{oid}.v1" or t["revision"]!=1 or target.get("level")!=level or target.get("domain")!=domain or domain not in DIMENSIONS:
                errors.append(f"invalid/duplicate checkpoint outcome: {tid}")
            ids.add(tid)
            seen.add(oid)
            tasks[tid]=t
            if mode not in MODES or t["requirements"]!=MODES.get(mode) or t["assistance"]!="none" or not nonempty(t["prompt"]) or not isinstance(t["stimulus"],str):
                errors.append(f"invalid checkpoint requirements: {tid}")
            cid=f"clip.checkpoint.{oid}.v1" if mode.startswith("hear") else None
            if t["clip_id"]!=cid or t["availability"]!=("awaiting_reviewed_audio" if cid else "draft_text" if mode=="text" else "requires_speech_runtime"):
                errors.append(f"invalid checkpoint availability: {tid}")
            if domain=="listening" and not mode.startswith("hear") or domain=="speaking" and mode not in ("say","dialogue","hear_say","hear_say_write") or domain=="phonology" and mode=="text":
                errors.append(f"invalid checkpoint domain modality: {tid}")
        for k in private["keys"]:
            tid=k["task_id"]
            t=tasks.get(tid)
            if set(k)!=KEY_FIELDS or t is None or tid in keys_seen:
                errors.append(f"invalid/duplicate checkpoint key: {tid}")
                continue
            keys_seen.add(tid)
            if k["revision"]!=1 or k["outcome_id"]!=t["outcome_id"] or k["dimensions"]!=DIMENSIONS[t["domain"]] or k["status"]!="draft" or not nonempty(k["criterion"]):
                errors.append(f"invalid checkpoint criterion: {tid}")
            seg=k["segments"]
            if not isinstance(seg,list) or bool(seg)!=bool(t["clip_id"]) or any(not isinstance(s,dict) or set(s)!={"speaker","text","direction"} or not all(nonempty(v) for v in s.values()) for s in seg):
                errors.append(f"invalid checkpoint audio script: {tid}")
            if (t["modality"]=="dialogue" and not nonempty(k["role"])) or (t["modality"]!="dialogue" and k["role"] is not None):
                errors.append(f"invalid checkpoint role: {tid}")
    if levels_seen!=set(levels) or seen!=expected or keys_seen!=ids:
        errors.append("missing/unknown checkpoint levels, outcomes or keys")
    return errors
