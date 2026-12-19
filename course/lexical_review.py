"""Additional authored lexical review contexts, outside the initial practice sequence."""
import hashlib
import json
import unicodedata
from collections import defaultdict

if __package__:
    from .lexical_schema import reveals_production_answer
else:
    from lexical_schema import reveals_production_answer

def norm(value):
    return " ".join(unicodedata.normalize("NFKC",value).casefold().split())

def load_review_banks(root,m,read):
    """Return public tasks and private keys, checked against canonical lexical senses."""
    def checked(path,digest):
        raw=read(root,path).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=digest:
            raise ValueError("Lexical review hash mismatch: "+path)
        return json.loads(raw)
    senses,initial,initial_keys={},defaultdict(list),{}
    for e in m["materials"]:
        if e["kind"]!="lexical_unit":
            continue
        unit=checked(e["path"],e["sha256"])
        for s in unit["senses"]:
            senses[s["id"]]=(unit,s)
        for t in unit["tasks"]:
            if t["sense_id"]:
                initial[t["sense_id"]].append(t)
    for e in m["lexical_scoring"]:
        for k in checked(e["path"],e["sha256"])["keys"]:
            initial_keys[k["task_id"]]=k
    tasks,keys,seen_levels=[],[],set()
    for e in m["lexical_review_banks"]:
        level=e["level"]
        if set(e)!={"level","path","sha256","scoring_path","scoring_sha256"} or level in seen_levels or level not in ("A0","A1","A2","B1","B2","C1"):
            raise ValueError("Invalid lexical review index")
        seen_levels.add(level)
        pub=checked(e["path"],e["sha256"])
        priv=checked(e["scoring_path"],e["scoring_sha256"])
        for obj,field in ((pub,"tasks"),(priv,"keys")):
            if set(obj)!={"schema_version","status","level",field} or obj["schema_version"]!=1 or obj["status"]!="draft" or obj["level"]!=level or not isinstance(obj[field],list):
                raise ValueError("Invalid lexical review bank")
        expected={sid for sid,(unit,s) in senses.items() if unit["level"]==level}
        by_id={}
        seen=set()
        for t in pub["tasks"]:
            sid=t["sense_id"]
            if sid not in expected or sid in seen or t["id"]!=f"task.{sid}.review.1" or set(t)!={"id","sense_id","phase","modality","prompt","assistance","evidence_candidate"}:
                raise ValueError("Invalid lexical review task")
            unit,sense=senses[sid]
            phase="production" if sense["learning_target"]=="productive_target" else "recognition"
            if t["phase"]!=phase or t["modality"]!="text" or t["assistance"]!="none" or t["evidence_candidate"]!="delayed_recall" or not isinstance(t["prompt"],str) or not t["prompt"].strip():
                raise ValueError("Invalid lexical review modality/phase")
            if norm(t["prompt"]) in {norm(x["prompt"]) for x in initial[sid]}:
                raise ValueError("Reused lexical practice prompt")
            by_id[t["id"]]=t
            seen.add(sid)
        if seen!=expected:
            raise ValueError("Incomplete lexical review level")

        seen_keys=set()
        for k in priv["keys"]:
            tid=k["task_id"]
            t=by_id.get(tid)
            if t is None or tid in seen_keys:
                raise ValueError("Duplicate or unknown lexical review key")
            old=initial_keys[f"task.{t['sense_id']}.{t['phase']}"]
            if set(k)!=set(old) or any(k[field]!=old[field] for field in old if field not in ("task_id","criterion")) or not isinstance(k["criterion"],str) or not k["criterion"].strip():
                raise ValueError("Invalid lexical review reference")
            seen_keys.add(tid)
        if seen_keys!=set(by_id):
            raise ValueError("Missing lexical review key")
        tasks.extend(pub["tasks"])
        keys.extend(priv["keys"])
    return tasks,keys

def check_authoring_sources(root,m,read):
    """Build-time consistency check; deployed packages need no authoring directory."""
    tasks,keys=load_review_banks(root,m,read)
    references={key["task_id"]:key["reference"] for key in keys}
    for task in tasks:
        if task["phase"]=="production" and reveals_production_answer(task["prompt"],references[task["id"]]):
            raise ValueError(f"Review prompt reveals the answer: {task['id']}")
    for entry in m["lexical_review_banks"]:
        level=entry["level"]
        source=json.loads(read(root,f"authoring/lexis/review_{level.lower()}.json").read_bytes())
        if set(source)!={"schema_version","status","level","records"} or source["schema_version"]!=1 or source["status"]!="draft" or source["level"]!=level or not isinstance(source["records"],list):
            raise ValueError("Invalid lexical review authoring source")
        expected=[{"sense_id":t["sense_id"],"context":t["prompt"]} for t in tasks if t["sense_id"].split(".")[2].upper()==level]
        if source["records"]!=expected:
            raise ValueError("Lexical review source and published tasks differ")
