"""Conservative bridge from guided exposure to exact course lexical senses.

Sidecar bindings are reviewed authoring assertions, not inferred by an LLM.
A completed model proves only recorded exposure, never independent mastery.
Unbound steps and unreviewed content never unlock arbitrary bank tasks.
"""
import json
from pathlib import Path
if __package__:
    from .lesson_planner import LessonPlan,normalize,route_registry
else:
    from lesson_planner import LessonPlan,normalize,route_registry


def load_alignment(course):
    root=course.package.root/"authoring"/"lessons"
    path=root/"alignment.json"
    if not path.is_file():
        return {}
    raw=json.loads(path.read_bytes())
    if not isinstance(raw,dict) or set(raw)!={"schema_version","routes"} or raw["schema_version"]!=1 or not isinstance(raw["routes"],list):
        raise ValueError("Invalid guided alignment schema")
    registry={entry["route_id"]:(level,phase) for (level,phase),entry in route_registry(course).items()}
    result={}
    for entry in raw["routes"]:
        if not isinstance(entry,dict) or set(entry)!={"route_id","links"}:
            raise ValueError("Invalid alignment route")
        rid=entry["route_id"]
        if not isinstance(rid,str) or rid not in registry or rid in result or not isinstance(entry["links"],list):
            raise ValueError("Unknown or duplicate alignment route")
        plan=LessonPlan(course,*registry[rid])
        links={}
        for link in entry["links"]:
            if not isinstance(link,dict) or set(link)!={"step_id","target","kind","cue","instruction"} or any(not isinstance(v,str) or not v.strip() for v in link.values()):
                raise ValueError("Invalid alignment binding")
            sid,target=link["step_id"],link["target"]
            if sid not in plan.steps or sid in links:
                raise ValueError("Unknown or duplicate alignment step")
            lesson,step=plan.steps[sid]
            t=course.targets.get(target)
            if link["kind"]!="lexical_exposure" or step["kind"]!="model" or link["cue"]!=step["cue"] or link["instruction"]!=step["instruction"]:
                raise ValueError("Alignment teaching step changed")
            if not t or t["kind"]!="lexical_unit" or t["sense_id"]!=target or t["outcome_id"] not in lesson["outcomes"]:
                raise ValueError("Alignment must reference a scoped lexical sense")
            senses=course.lesson(target)["senses"]
            if len(senses)!=1 or senses[0]["id"]!=target or normalize(senses[0]["expression"])!=normalize(step["cue"]):
                raise ValueError("Alignment expression mismatch")
            links[sid]=dict(link)
        result[rid]=links
    return result


def exposure_snapshot(plan,observations,alignment):
    """Project typed model observations onto exact sense IDs; no grading."""
    bindings=alignment.get(plan.route_id,{})
    by_target={}
    for row in observations:
        link=bindings.get(row["step_id"])
        if not link or (row["source"],row["observation"]) not in (
                ("speech","transcript_match"),("acknowledgement","acknowledged")):
            continue
        target=link["target"]
        record=by_target.setdefault(target,{"target":target,"exposure_steps":[],"last_exposure_at":None,
                                          "status":"modeled_exposure_only","independent_mastery":False})
        record["exposure_steps"].append(row["step_id"])
        record["last_exposure_at"]=row["observed_at"]
    return sorted(by_target.values(),key=lambda x:x["target"])
