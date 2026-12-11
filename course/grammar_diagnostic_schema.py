"""Draft second grammar diagnostic contexts, separate from practice and initial forms."""
import hashlib
import json
import unicodedata

TASK_FIELDS={"id","outcome_id","revision","domain","modality","stimulus","prompt","assistance","availability"}
KEY_FIELDS={"task_id","outcome_id","criterion","dimensions","status"}

def checked(root, path, digest, read):
    raw=read(root,path).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=digest:
        raise ValueError("Grammar diagnostic hash mismatch: "+path)
    return json.loads(raw)

def signature(text):
    return " ".join(unicodedata.normalize("NFKC",text).casefold().split())

def load_delayed(root, manifest, objectives, read, levels):
    e=manifest["grammar_delayed"]
    if set(e)!={"levels","path","sha256","scoring_path","scoring_sha256"} or not e["levels"] or len(set(e["levels"]))!=len(e["levels"]) or not set(e["levels"])<=set(levels):
        raise ValueError("Invalid grammar delayed index")
    expected={o["id"] for o in objectives.values() if "group_id" in o and o["domain"]=="grammar" and o["level"] in e["levels"]}
    public=checked(root,e["path"],e["sha256"],read)
    private=checked(root,e["scoring_path"],e["scoring_sha256"],read)
    for payload,field in ((public,"tasks"),(private,"keys")):
        if set(payload)!={"schema_version","status",field} or payload["schema_version"]!=1 or payload["status"]!="draft" or not isinstance(payload[field],list):
            raise ValueError("Invalid grammar delayed payload")
    known=set()
    for entry in manifest["materials"]:
        if entry["kind"]=="grammar_unit":
            material=json.loads(read(root,entry["path"]).read_bytes())
            known.update(signature(t["prompt"]) for t in material["tasks"])
    for entry in manifest["assessments"]:
        exam=checked(root,entry["path"],entry["sha256"],read)
        known.update(signature(t["prompt"]) for t in exam["tasks"] if t["domain"]=="grammar")
    for entry in manifest["checkpoint_banks"]:
        bank=checked(root,entry["path"],entry["sha256"],read)
        known.update(signature(t["prompt"]) for t in bank["tasks"] if t["domain"]=="grammar")
    for entry in manifest["grammar_recognition"]:
        # Recognition banks use separate public prompts; inspect if present.
        if "path" in entry:
            bank=json.loads(read(root,entry["path"]).read_bytes())
            for t in bank.get("tasks",[]):
                if isinstance(t.get("prompt"),str):
                    known.add(signature(t["prompt"]))
    by_id,seen={},set()
    for t in public["tasks"]:
        if set(t)!=TASK_FIELDS:
            raise ValueError("Invalid grammar delayed public fields")
        oid=t["outcome_id"]
        if oid not in expected or oid in seen or t["id"]!=f"delayed.{oid}.v1" or t["revision"]!=1 or t["domain"]!="grammar" or t["modality"]!="text" or t["assistance"]!="none" or t["availability"]!="draft_text" or not isinstance(t["stimulus"],str) or not isinstance(t["prompt"],str) or not t["prompt"].strip():
            raise ValueError("Invalid grammar delayed task: "+str(oid))
        sig=signature(t["prompt"])
        if sig in known:
            raise ValueError("Reused grammar delayed prompt: "+t["id"])
        known.add(sig)
        seen.add(oid)
        by_id[t["id"]]=t
    if seen!=expected:
        raise ValueError("Incomplete grammar delayed coverage")
    keys={}
    for k in private["keys"]:
        tid=k["task_id"]
        if set(k)!=KEY_FIELDS or tid not in by_id or tid in keys or k["outcome_id"]!=by_id[tid]["outcome_id"] or k["dimensions"]!=["target_form","meaning"] or k["status"]!="draft" or not isinstance(k["criterion"],str) or not k["criterion"].strip():
            raise ValueError("Invalid grammar delayed scorer")
        keys[tid]=k
    if set(keys)!=set(by_id):
        raise ValueError("Incomplete grammar delayed scoring")
    return public["tasks"],private["keys"]
