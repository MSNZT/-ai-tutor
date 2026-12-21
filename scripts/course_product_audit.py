"""Инвентаризация маршрутов и открытых банков упражнений без запуска моделей.

Не читает БД ученика, не запускает тесты, не выставляет оценки.
Флаги — кандидаты для редакторской проверки, не доказанные дефекты.
"""
import argparse
from collections import Counter
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import sys
import unicodedata

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from course.guided_templates import compile_extension
from course.guided_presentation import presented_step

LEVELS=("A0","A1","A2","B1","B2","C1")
BANKS=("materials","assessments","grammar_recognition","checkpoint_banks",
       "grammar_delayed","lexis_delayed","reading_delayed","writing_delayed",
       "remaining_delayed","lexical_review_banks")

def load(root,path,sha=None):
    raw=(root/path).read_bytes()
    if sha and hashlib.sha256(raw).hexdigest()!=sha:
        raise ValueError(f"Изменён артефакт: {path}")
    return json.loads(raw)

class RecipeSource:
    def __init__(self,root,manifest):
        self.root=root
        self.manifest=manifest
    def lesson(self,target):
        entry=next(e for e in self.manifest["materials"] if target in e["objective_ids"]
                   and e["kind"] in ("lexical_unit","skill_case"))
        return load(self.root,entry["path"],entry["sha256"])

def norm(text):
    return " ".join(re.sub(r"[^\w\s']"," ",unicodedata.normalize("NFKC",text).casefold()).split())

def route_policy(step):
    kind=step["kind"]
    if kind=="conversation":
        return "fixed_role_then_rubric" if step["cues"] else "llm_role_then_rubric"
    if kind in ("listen_choice","dictation"):return "hidden_audio_local"
    if kind in ("read_choice","write"):return "board_local_with_help"
    if kind=="study":return "explanation_acknowledgement"
    if kind in ("model","number"):return "closed_form_with_help"
    return "local_match_then_semantic"

def guided_inventory(root,manifest):
    base=root/"authoring"/"lessons"
    patches=load(base,"step_presentation.json")["steps"]
    presentation=load(base,"presentation.json")
    response_policy=load(base,"response_policy.json")
    rows=[]; lessons=[]; sources=[]
    for route in load(base,"index.json")["routes"]:
        paths=[route["path"],route.get("extension"),route.get("supplement"),
               *route.get("addenda",[]),*route.get("late_addenda",[])]
        previous_lesson=None
        for path in filter(None,paths):
            source=load(base,path)
            sources.append(path)
            if "recipes" in source:
                source=compile_extension(RecipeSource(root,manifest),source)
            for lesson in source["lessons"]:
                steps=lesson["steps"]
                counts=Counter(s["kind"] for s in steps)
                lessons.append({"level":route["level"],"route":route["route_id"],
                                "id":lesson["id"],"title":lesson["title"],"kinds":dict(counts),
                                "source":path,"requires_route":route.get("requires"),
                                "previous_lesson":previous_lesson,"goal":lesson["goal"],
                                "outcomes":lesson["outcomes"],
                                "introduction":presentation["routes"][route["route_id"]][lesson["id"]],
                                "summary":presentation["summaries"][route["route_id"]][lesson["id"]],
                                "no_independent_speech":not any(counts[k] for k in ("respond","recall","personal","number","conversation"))})
                previous_lesson=lesson["id"]
                previous=""
                for position,s in enumerate(steps,1):
                    e=presented_step(patches,s)
                    instruction=norm(e["instruction"])
                    flags=[]
                    if not instruction:flags.append("empty_instruction")
                    if previous==instruction:flags.append("same_instruction_as_previous")
                    if s["kind"]=="recall" and any(len(norm(x).split())>=2 and
                                (" "+norm(x)+" ") in (" "+instruction+" ") for x in s.get("accept",[])):
                        flags.append("accepted_phrase_in_retrieval_instruction")
                    if s["kind"]=="conversation" and s["cues"]:
                        flags.append("fixed_conversation_contract")
                    # An authentic reply can repeat a greeting heard in the cue.
                    # This is useful practice, but not proof of unaided recall.
                    if s["kind"]=="respond" and any(norm(x) and
                            (" "+norm(x)+" ") in (" "+norm(s["cue"])+" ")
                            for x in s.get("accept",[])):
                        flags.append("response_target_in_cue")
                    if s["kind"]=="personal" and any(norm(x) and
                            (" "+norm(x)+" ") in (" "+instruction+" ")
                            for x in s.get("accept",[])):
                        flags.append("personal_pattern_in_instruction")
                    rows.append({"level":route["level"],"route":route["route_id"],"lesson":lesson["id"],
                                 "source":path,"position":position,"id":s["id"],"kind":s["kind"],
                                 "policy":route_policy(s),"instruction":e["instruction"],
                                 "cue":s.get("cue"),"cues":s.get("cues"),"cue_order":e.get("cue_order"),
                                 "cue_parts":s.get("cue_parts"),"stimulus":e.get("stimulus"),
                                 "options":s.get("options"),"accept":s.get("accept"),
                                 "strict_form":s.get("strict_form",False),
                                 "response_aliases":response_policy["aliases"].get(s["id"],{}),
                                 "reply":response_policy["replies"].get(s["id"],{}).get("replacement",s.get("reply")),
                                 "hint":e.get("hint"),"retry_explanation":e.get("retry_explanation"),
                                 "flags":flags})
                    previous=instruction
    levels={}
    for level in LEVELS:
        selected=[s for s in rows if s["level"]==level]
        ls=[l for l in lessons if l["level"]==level]
        levels[level]={"lessons":len(ls),"steps":len(selected),
                       "kinds":dict(Counter(s["kind"] for s in selected)),
                       "policies":dict(Counter(s["policy"] for s in selected)),
                       "lessons_without_independent_speech":sum(l["no_independent_speech"] for l in ls)}
    ids=[s["id"] for s in rows]
    return {"levels":levels,"sources":sources,"lessons":lessons,"steps":rows,
            "presentation_missing":sorted(set(ids)-patches.keys()),
            "presentation_unused":sorted(patches.keys()-set(ids)),
            "duplicate_step_ids":[k for k,n in Counter(ids).items() if n>1]}

def task_lists(value):
    """Task banks use top-level or nested tasks arrays, not private scores."""
    if isinstance(value,dict):
        for key,item in value.items():
            if key=="tasks" and isinstance(item,list):
                yield from (t for t in item if isinstance(t,dict) and isinstance(t.get("id"),str))
            elif isinstance(item,(dict,list)):
                yield from task_lists(item)
    elif isinstance(value,list):
        for item in value:
            yield from task_lists(item)

def bank_level(task,value,entry):
    declared=task.get("level") or value.get("level") or entry.get("level")
    if declared:return declared
    # Delayed banks contain all levels. Their IDs and outcome IDs carry the level.
    for field in ("outcome_id","sense_id","id"):
        match=re.search(r"(?:^|\.)en\.(a0|a1|a2|b1|b2|c1)\.",task.get(field) or "")
        if match:return match[1].upper()
    return None

def public_banks(root,manifest):
    artifacts=[]; tasks=[]
    for kind in BANKS:
        entries=manifest.get(kind,[])
        if isinstance(entries,dict):entries=[entries]
        for e in entries:
            path=e.get("public_path",e.get("path"))
            sha=e.get("public_sha256",e.get("sha256"))
            value=load(root,path,sha)
            matches=list(task_lists(value))
            artifacts.append({"kind":kind,"path":path,"task_count":len(matches)})
            for t in matches:
                tasks.append({"bank":kind,"path":path,"id":t["id"],
                              "level":bank_level(t,value,e),
                              "modality":t.get("modality"),"format":t.get("format",t.get("kind")),
                              "availability":t.get("availability"),"evidence":t.get("evidence_candidate"),
                              "domain":t.get("domain"),"outcome_id":t.get("outcome_id"),"sense_id":t.get("sense_id")})
    ids=Counter(t["id"] for t in tasks)
    return {"artifacts":artifacts,"tasks":tasks,
            "by_bank":dict(Counter(t["bank"] for t in tasks)),
            "modalities":dict(Counter(t["modality"] or "not_declared" for t in tasks)),
            "by_level":dict(Counter(t["level"] or "not_declared" for t in tasks)),
            "availability":dict(Counter(t["availability"] or "not_declared" for t in tasks)),
            "duplicate_task_ids":[id for id,count in ids.items() if count>1]}

def supplemental(root):
    base=root/"authoring"/"lessons"
    files=[]
    for level in LEVELS:
        low=level.lower()
        for suffix in ("lexical_packs","lexical_supplement","transfer","speaking_transfer","free_talk"):
            if (base/f"{low}_{suffix}.json").exists():files.append(f"{low}_{suffix}.json")
    files += [f for f in ("extended_listening.json","adaptive_speaking.json") if (base/f).exists()]
    records=[]
    def walk(value,scope,label):
        if isinstance(value,dict):
            if isinstance(value.get("id"),str) and ("instruction" in value or "items" in value or "opening" in value):
                records.append({"file":label,"scope":scope,"id":value["id"],
                                "kind":value.get("kind","lexical_pack" if "items" in value else "free_talk"),
                                "items":len(value.get("items",[]))})
                return
            for key,child in value.items():
                if isinstance(child,(dict,list)):walk(child,scope+[key],label)
        elif isinstance(value,list):
            for child in value:walk(child,scope,label)
    for file in files:walk(load(base,file),[],file)
    return {"files":files,"records":records,"kinds":dict(Counter(r["kind"] for r in records))}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--guided-only",action="store_true",help="Только маршруты и дополнительные авторские упражнения")
    args=parser.parse_args()
    root=ROOT/"course"
    manifest=load(root,"manifest.json")
    report={"scope":"guided_only" if args.guided_only else "guided_and_public_banks",
            "course_version":manifest["version"],"real_learning_validated":False,
            "reviewed_audio_assets":len(manifest.get("assets",[])),
            "guided":guided_inventory(root,manifest),"supplemental":supplemental(root)}
    if not args.guided_only:report["public_banks"]=public_banks(root,manifest)
    folder=ROOT/"reports";folder.mkdir(exist_ok=True)
    path=folder/("product-audit-"+datetime.now().strftime("%Y%m%d-%H%M%S-%f")+".json")
    path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"levels":report["guided"]["levels"],"supplemental":report["supplemental"]["kinds"],
                      "public_banks":report.get("public_banks",{}).get("by_bank"),
                      "scope":report["scope"]},ensure_ascii=False,indent=2))
    print("Отчёт:",path)

if __name__=="__main__":main()
