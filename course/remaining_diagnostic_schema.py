"""Draft multimodal and remaining text contexts. No inferred audio or speech evidence."""
import hashlib
import json
import unicodedata
if __package__:
    from .checkpoint_schema import MODES, TASK_FIELDS, KEY_FIELDS
    from .assessment_schema import MODES as EXAM_MODES, DIMENSIONS
else:
    from checkpoint_schema import MODES, TASK_FIELDS, KEY_FIELDS
    from assessment_schema import MODES as EXAM_MODES, DIMENSIONS

ALL_MODES={**MODES,**EXAM_MODES}
def checked(root,path,digest,read):
    raw=read(root,path).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=digest:
        raise ValueError("Remaining diagnostic hash mismatch: "+path)
    return json.loads(raw)
def norm(s):
    return " ".join(unicodedata.normalize("NFKC",s).casefold().split())
def nonempty(s):
    return isinstance(s,str) and bool(s.strip())
def load_remaining(root,m,objectives,read):
    e=m["remaining_delayed"]
    if set(e)!={"path","sha256","scoring_path","scoring_sha256"}:
        raise ValueError("Invalid remaining diagnostic index")
    pub=checked(root,e["path"],e["sha256"],read)
    priv=checked(root,e["scoring_path"],e["scoring_sha256"],read)
    for payload,field in ((pub,"tasks"),(priv,"keys")):
        if set(payload)!={"schema_version","status",field} or payload["schema_version"]!=1 or payload["status"]!="draft" or not isinstance(payload[field],list):
            raise ValueError("Invalid remaining diagnostic payload")
    initial={}
    scripts=set()
    contexts=set()
    def script_signature(segments):
        return norm(" ".join(s["text"] for s in segments))
    def add_initial(tasks,keys):
        by_id={k["task_id"]:k for k in keys}
        for t in tasks:
            oid=t["outcome_id"]
            if oid in initial:
                raise ValueError("Duplicate initial diagnostic")
            initial[oid]=t
            key=by_id[t["id"]]
            if key["segments"]:
                scripts.add(script_signature(key["segments"]))
            if t["stimulus"]:
                contexts.add(norm(t["stimulus"]))
    for e0 in m["assessments"]:
        se=next(x for x in m["assessment_scoring"] if x["assessment_id"]==e0["id"])
        add_initial(checked(root,e0["path"],e0["sha256"],read)["tasks"],checked(root,se["path"],se["sha256"],read)["keys"])
    for e0 in m["checkpoint_banks"]:
        add_initial(checked(root,e0["path"],e0["sha256"],read)["tasks"],checked(root,e0["scoring_path"],e0["scoring_sha256"],read)["keys"])
    covered=set()
    for domain in ("grammar","lexis","reading","writing"):
        e0=m[domain+"_delayed"]
        covered.update(t["outcome_id"] for t in checked(root,e0["path"],e0["sha256"],read)["tasks"])
    expected={o["id"] for o in objectives.values() if "group_id" in o}-covered
    for e0 in m["audio_scoring"]:
        payload=checked(root,e0["path"],e0["sha256"],read)
        scripts.update(script_signature(s["segments"]) for s in payload["scripts"])
    for e0 in m["skill_scoring"]:
        payload=checked(root,e0["path"],e0["sha256"],read)
        scripts.update(norm(c["content"]) for c in payload["contexts"] if c["kind"]=="audio_script")
    for e0 in m["materials"]:
        if e0["kind"]=="skill_case":
            material=checked(root,e0["path"],e0["sha256"],read)
            if material.get("stimulus"):
                contexts.add(norm(material["stimulus"]))
            contexts.update(norm(t["stimulus"]) for t in material["tasks"] if t.get("stimulus"))
    seen=set()
    by_id={}
    for t in pub["tasks"]:
        if set(t)!=TASK_FIELDS:
            raise ValueError("Invalid remaining public fields")
        oid=t["outcome_id"]
        mode=t["modality"]
        if oid not in expected or oid in seen or t["domain"]!=objectives[oid]["domain"] or t["id"]!=f"delayed.{oid}.v1" or t["revision"]!=1 or mode!=initial[oid]["modality"] or mode not in ALL_MODES or t["requirements"]!=ALL_MODES[mode] or t["assistance"]!="none" or not nonempty(t["prompt"]) or not isinstance(t["stimulus"],str):
            raise ValueError("Invalid remaining diagnostic: "+str(oid))
        cid=f"clip.delayed.{oid}.v1" if mode.startswith("hear") else None
        availability="awaiting_reviewed_audio" if cid else "draft_text" if mode=="text" else "requires_speech_runtime"
        if t["clip_id"]!=cid or t["availability"]!=availability:
            raise ValueError("Invalid remaining availability: "+oid)
        if t["stimulus"]:
            sig=norm(t["stimulus"])
            if sig in contexts:
                raise ValueError("Reused remaining context: "+oid)
            contexts.add(sig)
        seen.add(oid)
        by_id[t["id"]]=t
    if seen!=expected:
        raise ValueError("Incomplete remaining diagnostic coverage")
    keyed=set()
    for k in priv["keys"]:
        tid=k["task_id"]
        if set(k)!=KEY_FIELDS or tid not in by_id or tid in keyed:
            raise ValueError("Invalid remaining scorer key")
        t=by_id[tid]
        if k["revision"]!=1 or k["outcome_id"]!=t["outcome_id"] or k["dimensions"]!=DIMENSIONS[t["domain"]] or k["status"]!="draft" or not nonempty(k["criterion"]):
            raise ValueError("Invalid remaining criterion: "+tid)
        seg=k["segments"]
        if not isinstance(seg,list) or bool(seg)!=bool(t["clip_id"]) or any(not isinstance(s,dict) or set(s)!={"speaker","text","direction"} or not all(nonempty(v) for v in s.values()) for s in seg):
            raise ValueError("Invalid remaining audio script: "+tid)
        if seg:
            sig=script_signature(seg)
            if sig in scripts:
                raise ValueError("Reused remaining audio script: "+tid)
            scripts.add(sig)
        if (t["modality"] in ("dialogue","dialogue_write") and not nonempty(k["role"])) or (t["modality"] not in ("dialogue","dialogue_write") and k["role"] is not None):
            raise ValueError("Invalid remaining role: "+tid)
        keyed.add(tid)
    if keyed!=set(by_id):
        raise ValueError("Incomplete remaining scorer coverage")
    return pub["tasks"],priv["keys"]
