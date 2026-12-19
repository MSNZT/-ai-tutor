"""Explicit lexical exposure from A1/A2/B1/B2/C1 teaching explanations.

Separate from modeled-speech alignment: a board acknowledgement proves
presentation only, not pronunciation, recall, productive skill or mastery.
"""
import json
if __package__:
    from .lesson_planner import LessonPlan,normalize,route_registry
    from .guided_presentation import load_step_presentation,presented_step
else:
    from lesson_planner import LessonPlan,normalize,route_registry
    from guided_presentation import load_step_presentation,presented_step

def load_vocabulary(course,*,level="A1"):
    if level not in ("A1","A2","B1","B2","C1"):
        return {}
    path=course.package.root/"authoring"/"lessons"/(level.lower()+"_vocabulary.json")
    if not path.is_file():
        return {}
    raw=json.loads(path.read_bytes())
    if not isinstance(raw,dict) or set(raw)!={"schema_version","routes"} or raw["schema_version"]!=1 or not isinstance(raw["routes"],list):
        raise ValueError("Invalid guided vocabulary package")
    registry={row["route_id"]:(level,phase) for (level,phase),row in route_registry(course).items()}
    patches=load_step_presentation(course.package.root)
    result={}
    for route in raw["routes"]:
        if not isinstance(route,dict) or set(route)!={"route_id","links"}:
            raise ValueError("Invalid vocabulary route")
        rid=route["route_id"]
        if not isinstance(rid,str) or rid not in registry or rid in result or registry[rid][0]!=level or not isinstance(route["links"],list):
            raise ValueError("Unknown vocabulary route")
        plan=LessonPlan(course,*registry[rid])
        by_step={}
        seen=set()
        for link in route["links"]:
            if not isinstance(link,dict) or set(link)!={"step_id","target","excerpt","expression","meaning_ru"} or any(not isinstance(v,str) or not v.strip() for v in link.values()):
                raise ValueError("Invalid vocabulary link")
            sid,target=link["step_id"],link["target"]
            if sid not in plan.steps or (sid,target) in seen:
                raise ValueError("Unknown or duplicate vocabulary link")
            seen.add((sid,target))
            lesson,step=plan.steps[sid]
            t=course.targets.get(target)
            if step["kind"]!="study" or not t or t["kind"]!="lexical_unit" or t["sense_id"]!=target or t["outcome_id"] not in lesson["outcomes"]:
                raise ValueError("Unscoped vocabulary link")
            instruction=presented_step(patches,step)["instruction"]
            if link["excerpt"] not in instruction:
                raise ValueError("Vocabulary explanation changed")
            sense=course.lesson(target)["senses"][0]
            if link["expression"]!=sense["expression"] or link["meaning_ru"]!=sense["meaning_ru"] or (" "+normalize(sense["expression"])+" ") not in (" "+normalize(link["excerpt"])+" "):
                raise ValueError("Vocabulary sense changed")
            by_step.setdefault(sid,[]).append(dict(link))
        result[rid]=by_step
    return result

def vocabulary_snapshot(plan,observations,bindings):
    by_target={}
    for row in observations:
        if (row["source"],row["observation"])!=("acknowledgement","acknowledged"):
            continue
        for link in bindings.get(plan.route_id,{}).get(row["step_id"],[]):
            target=link["target"]
            item=by_target.setdefault(target,{"target":target,"exposure_steps":[],
                "last_exposure_at":None,"status":"explained_exposure_only","independent_mastery":False})
            item["exposure_steps"].append(row["step_id"])
            stamp=row["observed_at"]
            item["last_exposure_at"]=max(stamp,item["last_exposure_at"] or stamp)
    return sorted(by_target.values(),key=lambda x:x["target"])
