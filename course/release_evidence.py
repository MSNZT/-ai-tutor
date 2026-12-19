"""Structural, version-bound evidence admission for course release gates.

A file existing on disk is not evidence that a gate passed. This contract
checks scope, subject revision and artifact integrity; it cannot authenticate
reviewers or prove the substance of a human review.
"""
from datetime import date
import hashlib
import json
from pathlib import Path
import re
if __package__:
    from .trajectory import DEPENDENCY_REVIEW_PATH
else:
    from trajectory import DEPENDENCY_REVIEW_PATH


def digest(raw):
    return hashlib.sha256(raw).hexdigest()

def subject_hash(root,manifest,read):
    # Changing release flags or adding gate evidence does not invalidate
    # evidence for the same underlying course. Changing source content does.
    subject={k:v for k,v in manifest.items() if k not in ("status","release_gates")}
    sources={}
    for k in ("standard","outcomes","outcome_policy","legacy_crosswalk"):
        if k in manifest:
            sources[manifest[k]]=digest(read(root,manifest[k]).read_bytes())
    if "legacy_crosswalk" in manifest:
        sources["legacy_inventory.json"]=digest(read(root,"legacy_inventory.json").read_bytes())
    registry_path="authoring/lessons/index.json"
    registry_raw=read(root,registry_path).read_bytes()
    sources[registry_path]=digest(registry_raw)
    for path in (DEPENDENCY_REVIEW_PATH,"authoring/lessons/alignment.json","authoring/lessons/skills.json","authoring/lessons/presentation.json","authoring/lessons/step_presentation.json","authoring/lessons/response_policy.json"):
        if (root/path).is_file():
            sources[path]=digest(read(root,path).read_bytes())
    for route in json.loads(registry_raw)["routes"]:
        names=[route[key] for key in ("path","extension","supplement") if key in route]
        names.extend(route.get("addenda",[]))
        names.extend(route.get("late_addenda",[]))
        for name in names:
            if not isinstance(name,str) or Path(name).name!=name:
                raise ValueError("Invalid guided source path")
            path="authoring/lessons/"+name
            sources[path]=digest(read(root,path).read_bytes())
    for path in ("authoring/assessment/a0_bridge_pilot_public.json","authoring/assessment/a0_bridge_pilot_examiner.json"):
        if (root/path).is_file():
            sources[path]=digest(read(root,path).read_bytes())
    # Course-owned runtime files are part of the reviewed implementation.
    # This includes the planner, templates, validation and evidence logic.
    for path in sorted(root.glob("*.py")):
        sources[path.name]=digest(read(root,path.name).read_bytes())
    raw=json.dumps({"manifest":subject,"sources":sources},sort_keys=True,
                   ensure_ascii=False,separators=(",",":"),allow_nan=False).encode("utf-8")
    return digest(raw)

def check_evidence(root,manifest,level,gate,rel,read,subject=None):
    if not isinstance(rel,str) or not rel.endswith(".json"):
        raise ValueError("Release evidence must be a structured JSON review record")
    record=json.loads(read(root,rel).read_bytes())
    fields={"schema_version","course_version","subject_sha256","level","gate","result",
            "reviewer","reviewed_on","implementation_revision","artifacts"}
    if not isinstance(record,dict) or set(record)!=fields or record["schema_version"]!=1:
        raise ValueError("Invalid release evidence schema")
    expected=subject if subject is not None else subject_hash(root,manifest,read)
    if (record["course_version"],record["subject_sha256"],record["level"],record["gate"],record["result"])!=(manifest["version"],expected,level,gate,"passed"):
        raise ValueError("Release evidence scope, version or subject mismatch")
    if not isinstance(record["reviewer"],str) or not record["reviewer"].strip():
        raise ValueError("Named reviewer required")
    if not isinstance(record["reviewed_on"],str):
        raise ValueError("Review date required")
    date.fromisoformat(record["reviewed_on"])
    revision=record["implementation_revision"]
    if not isinstance(revision,str) or not re.fullmatch(r"[0-9a-f]{40,64}",revision):
        raise ValueError("Implementation revision required")
    artifacts=record["artifacts"]
    if not isinstance(artifacts,list) or not artifacts:
        raise ValueError("Review artifacts required")
    seen=set()
    for artifact in artifacts:
        if not isinstance(artifact,dict) or set(artifact)!={"path","sha256","description"}:
            raise ValueError("Invalid review artifact")
        path=artifact["path"]
        if not isinstance(path,str) or path==rel or path in seen or not isinstance(artifact["description"],str) or not artifact["description"].strip():
            raise ValueError("Invalid or duplicate review artifact")
        seen.add(path)
        payload=read(root,path).read_bytes()
        if not payload or artifact["sha256"]!=digest(payload):
            raise ValueError("Empty or changed review artifact")
    return True
