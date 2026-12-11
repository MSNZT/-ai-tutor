"""Draft second grammar diagnostic contexts, separate from practice and initial forms."""
import hashlib
import json
import unicodedata
if __package__:
    from .assessment_schema import DIMENSIONS
else:
    from assessment_schema import DIMENSIONS

MATERIAL_KINDS={"grammar":"grammar_unit","lexis":"lexical_unit","reading":"skill_case","writing":"skill_case"}

TASK_FIELDS={"id","outcome_id","revision","domain","modality","stimulus","prompt","assistance","availability"}
KEY_FIELDS={"task_id","outcome_id","criterion","dimensions","status"}

def checked(root, path, digest, read):
    raw=read(root,path).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=digest:
        raise ValueError("Text diagnostic hash mismatch: "+path)
    return json.loads(raw)

def signature(text):
    return " ".join(unicodedata.normalize("NFKC",text).casefold().split())

def load_delayed(root, manifest, objectives, read, levels, domain="grammar"):
    if domain not in MATERIAL_KINDS:
        raise ValueError("Unsupported text diagnostic domain")
    e=manifest[domain+"_delayed"]
    if set(e)!={"levels","path","sha256","scoring_path","scoring_sha256"} or not e["levels"] or len(set(e["levels"]))!=len(e["levels"]) or not set(e["levels"])<=set(levels):
        raise ValueError("Invalid text delayed index")
    expected={o["id"] for o in objectives.values() if "group_id" in o and o["domain"]==domain and o["level"] in e["levels"]}
    public=checked(root,e["path"],e["sha256"],read)
    private=checked(root,e["scoring_path"],e["scoring_sha256"],read)
    for payload,field in ((public,"tasks"),(private,"keys")):
        if set(payload)!={"schema_version","status",field} or payload["schema_version"]!=1 or payload["status"]!="draft" or not isinstance(payload[field],list):
            raise ValueError("Invalid text delayed payload")
    known=set()
    known_stimuli=set()
    initial_modes={}
    for entry in manifest["materials"]:
        if entry["kind"]==MATERIAL_KINDS[domain]:
            material=json.loads(read(root,entry["path"]).read_bytes())
            if domain in ("reading","writing") and material["domain"]!=domain:
                continue
            known.update(signature(t["prompt"]) for t in material["tasks"])
            if material.get("stimulus"):
                known_stimuli.add(signature(material["stimulus"]))
            known_stimuli.update(signature(t["stimulus"]) for t in material["tasks"] if t.get("stimulus"))
    for entry in manifest["assessments"]:
        exam=checked(root,entry["path"],entry["sha256"],read)
        for t in exam["tasks"]:
            if t["domain"]==domain:
                known.add(signature(t["prompt"]))
                initial_modes[t["outcome_id"]]=t["modality"]
                if t["stimulus"]:
                    known_stimuli.add(signature(t["stimulus"]))
    for entry in manifest["checkpoint_banks"]:
        bank=checked(root,entry["path"],entry["sha256"],read)
        for t in bank["tasks"]:
            if t["domain"]==domain:
                known.add(signature(t["prompt"]))
                initial_modes[t["outcome_id"]]=t["modality"]
                if t["stimulus"]:
                    known_stimuli.add(signature(t["stimulus"]))
    if not expected<=set(initial_modes):
        raise ValueError("Missing initial diagnostic outcomes")
    expected={oid for oid in expected if initial_modes[oid]=="text"}
    if domain=="grammar":
        recognition=manifest["grammar_recognition"]
        bank=checked(root,recognition["public_path"],recognition["public_sha256"],read)
        known.update(signature(t["prompt"]) for t in bank["tasks"])
    by_id,seen={},set()
    for t in public["tasks"]:
        if set(t)!=TASK_FIELDS:
            raise ValueError("Invalid text delayed public fields")
        oid=t["outcome_id"]
        if oid not in expected or oid in seen or t["id"]!=f"delayed.{oid}.v1" or t["revision"]!=1 or t["domain"]!=domain or t["modality"]!="text" or t["assistance"]!="none" or t["availability"]!="draft_text" or not isinstance(t["stimulus"],str) or not isinstance(t["prompt"],str) or not t["prompt"].strip():
            raise ValueError("Invalid text delayed task: "+str(oid))
        sig=signature(t["prompt"])
        if domain in ("reading","writing"):
            # A generic instruction (e.g. identify first and last name) may
            # recur with a genuinely different source. Reject source reuse.
            stimulus=signature(t["stimulus"])
            if not stimulus or stimulus in known_stimuli:
                raise ValueError("Missing or reused delayed stimulus: "+t["id"])
            known_stimuli.add(stimulus)
        else:
            if sig in known:
                raise ValueError("Reused text delayed prompt: "+t["id"])
            known.add(sig)
        seen.add(oid)
        by_id[t["id"]]=t
    if seen!=expected:
        raise ValueError("Incomplete text delayed coverage")
    keys={}
    for k in private["keys"]:
        tid=k["task_id"]
        if set(k)!=KEY_FIELDS or tid not in by_id or tid in keys or k["outcome_id"]!=by_id[tid]["outcome_id"] or k["dimensions"]!=DIMENSIONS[domain] or k["status"]!="draft" or not isinstance(k["criterion"],str) or not k["criterion"].strip():
            raise ValueError("Invalid text delayed scorer")
        keys[tid]=k
    if set(keys)!=set(by_id):
        raise ValueError("Incomplete text delayed scoring")
    return public["tasks"],private["keys"]
