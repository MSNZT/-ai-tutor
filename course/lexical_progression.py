"""Explicit author-draft relationships between repeated lexical forms.
No automatic sense equivalence, mastery, migration or app dependency.
"""
from collections import defaultdict
from copy import deepcopy
import hashlib
import json

RELATIONS={"first","same_meaning_revisit","inflection_revisit","contrast_revisit","register_revisit","distinct_sense"}
LEVELS=("A0","A1","A2","B1","B2","C1")

def load_progression(root,manifest,read):
    entry=manifest["lexical_progression"]
    if set(entry)!={"path","sha256"}:
        raise ValueError("Invalid lexical progression index")
    raw=read(root,entry["path"]).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=entry["sha256"]:
        raise ValueError("Lexical progression hash mismatch")
    data=json.loads(raw)
    if set(data)!={"schema_version","status","groups"} or data["schema_version"]!=1 or data["status"]!="author_draft":
        raise ValueError("Invalid lexical progression schema")
    forms=defaultdict(set)
    by_id={}
    for e in manifest["materials"]:
        if e["kind"]!="lexical_unit":
            continue
        material_raw=read(root,e["path"]).read_bytes()
        if hashlib.sha256(material_raw).hexdigest()!=e["sha256"]:
            raise ValueError("Lexical material integrity mismatch")
        material=json.loads(material_raw)
        for sense in material["senses"]:
            sid=sense["id"]
            if sid in by_id:
                raise ValueError("Duplicate lexical sense ID")
            form=sense["expression"].casefold()
            forms[form].add(sid)
            by_id[sid]=material["level"]
    repeated={f:ids for f,ids in forms.items() if len(ids)>1}
    seen=set()
    for group in data["groups"]:
        if set(group)!={"expression","members"}:
            raise ValueError("Invalid lexical progression group")
        form=group["expression"]
        if form in seen or form not in repeated:
            raise ValueError("Duplicate or unknown repeated form")
        seen.add(form)
        prior=set()
        for i,member in enumerate(group["members"]):
            if set(member)!={"sense_id","relation","related_to","note"}:
                raise ValueError("Invalid lexical progression member")
            sid,relation,related=member["sense_id"],member["relation"],member["related_to"]
            if sid in prior or sid not in repeated[form] or relation not in RELATIONS or not isinstance(member["note"],str) or not member["note"].strip():
                raise ValueError("Invalid lexical progression link")
            if i==0:
                if relation!="first" or related is not None:
                    raise ValueError("Invalid lexical progression anchor")
            elif relation=="first" or related not in prior or LEVELS.index(by_id[related])>LEVELS.index(by_id[sid]):
                raise ValueError("Invalid earlier lexical reference")
            prior.add(sid)
        if prior!=repeated[form]:
            raise ValueError("Missing or unknown lexical progression member")
    if seen!=set(repeated):
        raise ValueError("Unclassified repeated lexical forms")
    return deepcopy(data)
