"""Editorial A0 core pack schedule and conservative exposure/recall counts.

The authored 300-headword bank remains intact. Selected small packs have a
real lesson closing; the others remain manual library material. Skipping a
pack never blocks the guided lesson or means the learner failed a word.
"""
import json
from datetime import datetime
from pathlib import Path

PATH="authoring/lessons/a0_lexical_core.json"


def declarations(root):
    path=Path(root)/PATH
    if not path.is_file():
        return None
    data=json.loads(path.read_bytes())
    if (not isinstance(data,dict) or set(data)!={"schema_version","level","schedule"}
            or type(data["schema_version"]) is not int or data["schema_version"]!=1
            or data["level"]!="A0" or not isinstance(data["schedule"],list) or not data["schedule"]):
        raise ValueError("Invalid A0 lexical core schedule")
    ids=set()
    anchors=set()
    for row in data["schedule"]:
        if (not isinstance(row,dict) or set(row)!={"pack_id","after_lesson","purpose"}
                or any(not isinstance(v,str) or not v.strip() or len(v)>300 for v in row.values())
                or not row["pack_id"].startswith("a0.")
                or row["pack_id"] in ids or row["after_lesson"] in anchors):
            raise ValueError("Invalid or duplicate A0 lexical core assignment")
        ids.add(row["pack_id"])
        anchors.add(row["after_lesson"])
    return data["schedule"]


def pack_ids(course):
    rows=declarations(course.package.root)
    return None if rows is None else frozenset(r["pack_id"] for r in rows)


def schedule(course,packs=None):
    """Map real lesson closing IDs to the original, unchanged pack entries.

    The library still uses the original pack lesson ID. Both paths use the
    same fingerprint and DB row, so no duplicate exposure or extra credit.
    """
    rows=declarations(course.package.root)
    if rows is None:
        return None
    if __package__:
        from .guided_lexical_packs import load_all_packs
        from .lesson_planner import LessonPlan
    else:
        from guided_lexical_packs import load_all_packs
        from lesson_planner import LessonPlan
    if packs is None:
        packs=load_all_packs(course,level="A0")
    by_id={p["id"]:(rid,p) for rid,route in packs.items() for p in route.values()
           if rid.startswith("a0.")}
    plans={}
    result={}
    for row in rows:
        binding=by_id.get(row["pack_id"])
        if binding is None:
            raise ValueError("Unknown A0 lexical core pack: "+row["pack_id"])
        rid,pack=binding
        if rid not in plans:
            plans[rid]=LessonPlan(course,"A0",pack["phase"])
        plan=plans[rid]
        anchor=row["after_lesson"]
        if plan.route_id!=rid or plan.phase!=pack["phase"] or not any(
                l["id"]==anchor for l in plan.lessons):
            raise ValueError("A0 lexical core needs a closing in its owning phase: "+anchor)
        result.setdefault(rid,{})[anchor]=pack
    return result


def target_ids(course,packs=None):
    """Core pack senses only. Guided models and cardinal rules stay separate."""
    assigned=schedule(course,packs)
    return frozenset(i["target"] for route in (assigned or {}).values()
                     for pack in route.values() for i in pack["items"])


def latest_retrieval(rows):
    """Latest meaningful contextual result; skips/ungraded offers are neutral.

    The caller supplies already validated recall history (not self-ratings).
    An unsuccessful later retrieval removes the earlier positive candidate.
    """
    observations={}
    for row in rows:
        if (row.get("superseded") or not row.get("completed_at")
                or row.get("result") not in ("recalled","not_confirmed")):
            continue
        sid=row["sense_id"]
        stamp=datetime.fromisoformat(row["completed_at"])
        current=observations.get(sid)
        if current is None or stamp>=current[0]:
            observations[sid]=(stamp,row["result"])
    return {sid:value[1] for sid,value in observations.items()}


def progress(course,exposed,*,recalls=None,packs=None):
    """Read model only. Counting controlled recall never establishes mastery.

    If recall history was not supplied, report it as unavailable instead of
    silently inventing zero or a positive result.
    """
    assigned=schedule(course,packs)
    if assigned is None:
        return None
    exposed=set(exposed)
    confirmed=latest_retrieval(recalls) if recalls is not None else None
    models={sid for rid,links in course.guided_skills.lexical_models.items()
            if rid.startswith("a0.") for sid in links.values()}
    rows=[]
    for phase in course.trajectory["A0"]:
        phase_packs=[p for route in assigned.values() for p in route.values()
                     if p["phase"]==phase["id"]]
        ids={i["target"] for p in phase_packs for i in p["items"]}
        seen=ids&exposed
        recalled=(sum(confirmed.get(sid)=="recalled" for sid in seen)
                  if confirmed is not None else None)
        rows.append({"phase":phase["id"],"packs":len(phase_packs),
                     "pack_senses":len(ids),"pack_introduced":len(seen),
                     "pack_pending_introduction":len(ids-seen),
                     "pack_contextual_recall_confirmed":recalled})
    total={key:sum(r[key] for r in rows) for key in
           ("packs","pack_senses","pack_introduced","pack_pending_introduction")}
    total["pack_contextual_recall_confirmed"]=(sum(
         r["pack_contextual_recall_confirmed"] for r in rows) if confirmed is not None else None)
    if confirmed is not None:
        total["pack_pending_contextual_recall"]=total["pack_senses"]-total["pack_contextual_recall_confirmed"]
    else:
        total["pack_pending_contextual_recall"]=None
    return {**total,"phase_progress":rows,"guided_model_senses":len(models),
            "guided_model_introduced":len(models&exposed),
            "recall_history_available":confirmed is not None,
            "independent_mastery_established":False}


def authoring_rows(course,packs=None):
    assigned=schedule(course,packs)
    if assigned is None:
        return []
    declarations_by_id={r["pack_id"]:r for r in declarations(course.package.root)}
    return [{**declarations_by_id[p["id"]],"route_id":rid,"phase":p["phase"],
             "title":p["title"],"sense_ids":[item["target"] for item in p["items"]]}
            for rid,route in assigned.items() for p in route.values()]
