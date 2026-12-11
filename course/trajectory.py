"""Authored draft thematic trajectory. Navigation only; no mastery claim."""
import hashlib
import json
from copy import deepcopy

def load_trajectory(root,manifest,outcomes,read):
    index=manifest["trajectory"]
    if set(index)!={"path","sha256"}:
        raise ValueError("Invalid trajectory index")
    raw=read(root,index["path"]).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=index["sha256"]:
        raise ValueError("Trajectory hash mismatch")
    data=json.loads(raw)
    if set(data)!={"schema_version","status","levels"} or data["schema_version"]!=1 or data["status"]!="draft":
        raise ValueError("Invalid trajectory schema")
    expected={o["id"]:o for o in outcomes}
    if set(data["levels"])!={o["level"] for o in outcomes}:
        raise ValueError("Trajectory level mismatch")
    seen=set()
    for level,phases in data["levels"].items():
        if not isinstance(phases,list) or not phases:
            raise ValueError("Empty trajectory level")
        for i,p in enumerate(phases,1):
            if set(p)!={"id","title","goal","outcomes"} or p["id"]!=f"{level.lower()}.phase.{i:02}" or not all(isinstance(p[k],str) and p[k].strip() for k in ("title","goal")) or not p["outcomes"]:
                raise ValueError("Invalid trajectory phase")
            domains=set()
            for oid in p["outcomes"]:
                if oid in seen or oid not in expected or expected[oid]["level"]!=level:
                    raise ValueError("Duplicate or unknown trajectory outcome: "+oid)
                seen.add(oid)
                domains.add(expected[oid]["domain"])
            if len(domains)<3:
                raise ValueError("Trajectory must mix skill domains")
    if seen!=set(expected):
        raise ValueError("Incomplete trajectory coverage")
    return deepcopy(data["levels"])
