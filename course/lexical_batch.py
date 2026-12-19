"""Bulk authoring of original lexical material; draft packages only.

No automatic generation, provider calls, source imports, or learner DB writes.
Stage and validate the complete course before installing any changed file.
A0 additions use its existing optional audio-first supplemental library; existing route IDs stay intact.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path

if __package__:
    from . import compile_lexis
    from .lexical_completion import policy,canonical_form,headword,report
    from .lexical_breadth_audit import inventory,normal,LEVELS
    from .lesson_planner import normalize
    from .lexical_review import check_authoring_sources
    from .validate import read,validate
    from .reader import CoursePackage
    from .learning import PracticeCourse
    from .a1_extension_audit import inventory as extension_inventory
    from .guided_lexical_packs import load_all_packs
else:
    import compile_lexis
    from lexical_completion import policy,canonical_form,headword,report
    from lexical_breadth_audit import inventory,normal,LEVELS
    from lesson_planner import normalize
    from lexical_review import check_authoring_sources
    from validate import read,validate
    from reader import CoursePackage
    from learning import PracticeCourse
    from a1_extension_audit import inventory as extension_inventory
    from guided_lexical_packs import load_all_packs

ROOT=Path(__file__).resolve().parent
PACK_FIELDS={"level","phase","outcome_id","slug","title","scene","context","question","items"}
ITEM_FIELDS={"expression","meaning_ru","pos","example","cloze","recall"}
REVIEW_SUFFIX=" Это дополнительная письменная практика после интервала, не независимый экзамен."

def dump(obj):
    return (json.dumps(obj,ensure_ascii=False,indent=2)+"\n").encode("utf-8")

def load(root,path):
    return json.loads((root/path).read_bytes())

def put(root,path,obj,changed):
    raw=dump(obj)
    dest=root/path
    if not dest.is_file() or dest.read_bytes()!=raw:
        dest.write_bytes(raw)
        changed.add(path)
    return hashlib.sha256(raw).hexdigest()

def text(value,max_length):
    if (not isinstance(value,str) or not value.strip() or value!=value.strip()
            or len(value)>max_length or any(ord(c)<32 or 0xD800<=ord(c)<=0xDFFF for c in value)):
        raise ValueError("Invalid text field")
    return value

def english(value,max_length):
    value=text(value,max_length)
    if not re.search(r"[a-zA-Z]",value) or re.search(r"[А-Яа-яЁё]",value):
        raise ValueError("Expected English context")
    return value

def in_context(expression,context):
    word=normalize(expression)
    variants={word,word+"s",word+"es"}
    if word.endswith("y"):
        variants.add(word[:-1]+"ies")
    return any(" "+v+" " in " "+normalize(context)+" " for v in variants)

def exact_occurrence(expression,context):
    return " "+normalize(expression)+" " in " "+normalize(context)+" "

def plan(root,batch):
    """Pure validation and ID allocation. No package writes."""
    root=Path(root)
    if not isinstance(batch,dict) or set(batch)!={"schema_version","id","provenance","packs"} or batch["schema_version"]!=1:
        raise ValueError("Invalid batch schema")
    if batch["provenance"]!="original_project_draft":
        raise ValueError("Only original draft authoring accepted; no corpus/dictionary copy")
    batch_id=batch["id"]
    if not isinstance(batch_id,str) or not re.fullmatch(r"[a-z_]{1,60}",batch_id):
        raise ValueError("Invalid batch ID")
    if not isinstance(batch["packs"],list) or not 1<=len(batch["packs"])<=300:
        raise ValueError("Batch must contain 1–300 packs")
    p=policy(root)
    old=inventory(root,"C1")
    existing={normal(s["expression"]) for s in old}
    canonical={h for s in old if (h:=headword(s,p)) is not None}
    old_by_id={s["id"]:s for s in old}
    sense_keys={(normal(s["expression"]),s["pos"],normal(s["meaning_ru"])) for s in old}
    extended=set()
    trajectory=load(root,"trajectory.json")["levels"]
    sources={}
    supplements={}
    for level in LEVELS:
        l=level.lower()
        sources[level]=load(root,f"authoring/lexis/{l}.json")
        supplements[level]=load(root,f"authoring/lessons/{l}_lexical_supplement.json")
    lengths={r["outcome_id"]:len(r["senses"]) for src in sources.values() for r in src["records"]}
    used_packs={x["id"] for bank in supplements.values() for x in bank["packs"]}
    planned=[]
    for pack in batch["packs"]:
        if not isinstance(pack,dict) or not PACK_FIELDS<=set(pack) or set(pack)-PACK_FIELDS-{"speaking_prompt_ru"}:
            raise ValueError("Invalid pack fields")
        level=pack["level"]
        if level not in LEVELS:
            raise ValueError("Invalid level")
        phase=pack["phase"]
        oid=pack["outcome_id"]
        if oid not in lengths or not any(x["id"]==phase and oid in x["outcomes"] for x in trajectory[level]):
            raise ValueError("Unscoped lexical outcome")
        if not oid.startswith("en."+level.lower()+".lexis."):
            raise ValueError("Invalid lexical outcome level")
        slug=pack["slug"]
        if not isinstance(slug,str) or not re.fullmatch(r"[a-z_]{1,60}",slug):
            raise ValueError("Invalid pack slug")
        lesson="extra.batch_"+batch_id+"_"+slug
        pid=level.lower()+"."+lesson
        if pid in used_packs or len(pid)>400:
            raise ValueError("Duplicate or too long pack ID: "+pid)
        used_packs.add(pid)
        for k in ("title","scene"):
            text(pack[k],400)
        if "speaking_prompt_ru" in pack and (level!="A0"
                or not re.search(r"[А-Яа-яЁё]",text(pack["speaking_prompt_ru"],400))):
            raise ValueError("Invalid A0 speaking prompt")
        for k in ("context","question"):
            english(pack[k],400)
        if not isinstance(pack["items"],list) or not 1<=len(pack["items"])<=5:
            raise ValueError("A supplemental contextual pack must contain 1–5 items")
        items=[]
        for item in pack["items"]:
            if (not isinstance(item,dict) or not ITEM_FIELDS<=set(item)
                    or set(item)-ITEM_FIELDS-{"production_reference","production_cue_ru","learning_target","extends_sense_ids"}):
                raise ValueError("Invalid lexical item fields")
            expression=english(item["expression"],80)
            meaning=text(item["meaning_ru"],200)
            if not re.search(r"[А-Яа-яЁё]",meaning):
                raise ValueError("Expected Russian meaning")
            if item["pos"] not in p["eligible_pos"]:
                raise ValueError("Batch is for standalone lexical headwords")
            h=canonical_form(expression,p)
            if h is None or normal(expression)!=h:
                raise ValueError("Use a canonical standalone headword: "+expression)
            mode=item.get("learning_target","productive_target")
            if mode not in ("productive_target","receptive_first") or (level=="A0" and mode!="productive_target"):
                raise ValueError("Invalid learning target")
            sense_key=(h,item["pos"],normal(meaning))
            if sense_key in sense_keys:
                raise ValueError("Duplicate sense: "+expression)
            prior=item.get("extends_sense_ids")
            if prior is not None:
                if (not isinstance(prior,list) or not prior or any(not isinstance(v,str) for v in prior)
                        or len(set(prior))!=len(prior) or h in extended):
                    raise ValueError("Invalid or repeated sense extension")
                matching={sid for sid,x in old_by_id.items() if normal(x["expression"])==h}
                if (set(prior)!=matching or any(LEVELS.index(old_by_id[sid]["level"])>=LEVELS.index(level)
                                              for sid in prior)):
                    raise ValueError("Extension must cite all existing same-form senses at earlier levels")
                extended.add(h)
            elif h in canonical or normal(expression) in existing:
                raise ValueError("Duplicate or non-headword: "+expression)
            sense_keys.add(sense_key)
            canonical.add(h)
            existing.add(normal(expression))
            example=english(item["example"],300)
            if not in_context(expression,example) or not in_context(expression,pack["context"]):
                raise ValueError("Missing target in example or spoken context: "+expression)
            reference=english(item.get("production_reference",expression),100)
            if not re.fullmatch(r"[a-zA-Z]+(?:-[a-zA-Z]+)*",reference):
                raise ValueError("Expected one inflected or canonical answer")
            if normal(reference)!=normal(expression):
                raise ValueError("This bulk path requires a canonical-form answer; use separate authoring for inflection practice")
            recall=english(item["recall"],300)
            if mode=="productive_target":
                cloze=english(item["cloze"],300)
                if (cloze.count("___")!=1 or recall.count("___")!=1
                        or normalize(cloze)==normalize(recall)
                        or any(in_context(v,s.replace("___"," ")) for v in (expression,reference)
                               for s in (cloze,recall))
                        or normalize(cloze.replace("___",reference))==normalize(example)
                        or normalize(recall.replace("___",reference))==normalize(example)):
                    raise ValueError("Leaked answer or reused/invalid context: "+expression)
            elif (item["cloze"]!="" or "___" in recall or not in_context(expression,recall)
                  or normalize(recall)==normalize(example) or "production_reference" in item
                  or "production_cue_ru" in item):
                raise ValueError("Receptive sense needs a distinct recognition context, not production")
            if "production_cue_ru" in item:
                cue=text(item["production_cue_ru"],200)
                if not re.search(r"[А-Яа-яЁё]",cue) or exact_occurrence(expression,cue):
                    raise ValueError("Invalid production cue")
            lengths[oid]+=1
            sid=f"sense.{oid}.{lengths[oid]:03d}"
            authored={k:item[k] for k in ("expression","meaning_ru","pos","example","cloze")}
            for k in ("production_reference","production_cue_ru"):
                if k in item:
                    authored[k]=item[k]
            authored["learning_target"]=mode
            items.append({"id":sid,"authored":authored,"recall":recall})
        planned.append({"pack":pack,"id":pid,"lesson":lesson,"items":items})
    return planned

def build_stage(root,batch,planned):
    """Append source records, compile and reconstruct review indexes in staging."""
    root=Path(root)
    changed=set()
    original_manifest=load(root,"manifest.json")
    touched={x["pack"]["level"] for x in planned}
    per_level={}
    for level in touched:
        l=level.lower()
        author=f"authoring/lexis/{l}.json"
        supplement=f"authoring/lessons/{l}_lexical_supplement.json"
        review=f"authoring/lexis/review_{l}.json"
        a,s,r=load(root,author),load(root,supplement),load(root,review)
        per_level[level]=(author,supplement,review,a,s,r)
    for entry in planned:
        pack=entry["pack"]
        level,oid=pack["level"],pack["outcome_id"]
        _,_,_,a,s,r=per_level[level]
        record=next(x for x in a["records"] if x["outcome_id"]==oid)
        out=[]
        for item in entry["items"]:
            sid,auth=item["id"],item["authored"]
            record["senses"].append(auth)
            prompt=("Восстанови реплику или фразу ("+
                    auth.get("production_cue_ru",auth["meaning_ru"])+"). "+item["recall"]
                    if auth["learning_target"]=="productive_target" else
                    f'В новом контексте «{item["recall"]}» объясни по-русски смысл выражения «{auth["expression"]}».')
            r["records"].append({"sense_id":sid,"context":prompt})
            out.append({"target":sid,**{k:auth[k] for k in ("expression","meaning_ru","example")}})
        s["packs"].append({"id":entry["id"],"phase":pack["phase"],"lesson":entry["lesson"],
                           **{k:pack[k] for k in ("title","scene","context","question","speaking_prompt_ru") if k in pack},
                           "items":out})
    for author,supplement,review,a,s,r in per_level.values():
        for path,obj in ((author,a),(supplement,s),(review,r)):
            put(root,path,obj,changed)
    compile_lexis.build(root)
    m=load(root,"manifest.json")
    old_hashes={x["path"]:x["sha256"] for x in original_manifest["materials"]+original_manifest["lexical_scoring"]}
    changed.update(x["path"] for x in m["materials"]+m["lexical_scoring"]
                   if old_hashes.get(x["path"])!=x["sha256"])
    for level in touched:
        l=level.lower()
        re_entry=next(x for x in m["lexical_review_banks"] if x["level"]==level)
        score_entry=next(x for x in m["lexical_scoring"] if x["level"]==level)
        initial={k["task_id"]:k for k in load(root,score_entry["path"])["keys"] if k["sense_id"]}
        public=load(root,re_entry["path"])
        private=load(root,re_entry["scoring_path"])
        known={x["sense_id"] for x in public["tasks"]}
        for row in load(root,f"authoring/lexis/review_{l}.json")["records"]:
            sid=row["sense_id"]
            if sid in known:
                continue
            phase="production" if f"task.{sid}.production" in initial else "recognition"
            key=initial[f"task.{sid}.{phase}"]
            tid=f"task.{sid}.review.1"
            public["tasks"].append({"id":tid,"sense_id":sid,"phase":phase,"modality":"text",
                                    "prompt":row["context"],"assistance":"none",
                                    "evidence_candidate":"delayed_recall"})
            private["keys"].append({**key,"task_id":tid,"criterion":key["criterion"]+REVIEW_SUFFIX})
            known.add(sid)
        re_entry["sha256"]=put(root,re_entry["path"],public,changed)
        re_entry["scoring_sha256"]=put(root,re_entry["scoring_path"],private,changed)
    put(root,"manifest.json",m,changed)
    changed.add("manifest.json")
    compile_lexis.build(root,check=True)
    check_authoring_sources(root,m,read)
    errors,_=validate(root)
    if errors:
        raise ValueError("Staged package invalid: "+"; ".join(errors))
    course=PracticeCourse(CoursePackage(root,allow_draft=True))
    for level in touched:
        if level == "A0":
            introduced={i["target"] for route in load_all_packs(course,level=level).values()
                        for pack in route.values() for i in pack["items"]}
            new={i["id"] for x in planned if x["pack"]["level"]==level for i in x["items"]}
            if not new<=introduced:
                raise ValueError("Missing new A0 introduction path")
        elif extension_inventory(course,level)["missing_introduction_sense_ids"]:
            raise ValueError("Incomplete lexical introduction paths: "+level)
    expected={i["id"] for x in planned for i in x["items"]}
    if not expected<=set(course.review_tasks) or not expected<=set(course.targets):
        raise ValueError("Missing staged target or delayed review")
    return changed

def _replace(dest,raw):
    with tempfile.NamedTemporaryFile(dir=dest.parent,delete=False) as f:
        temp=Path(f.name)
        f.write(raw)
    try:
        os.chmod(temp,dest.stat().st_mode & 0o777)
        os.replace(temp,dest)
    finally:
        if temp.exists():
            temp.unlink()

def run(root,batch,apply=False):
    """Validate in a temporary copy; no write on validation or conflict failure."""
    root=Path(root).resolve()
    compile_lexis.build(root,check=True)
    m=load(root,"manifest.json")
    check_authoring_sources(root,m,read)
    planned=plan(root,batch)
    before=report(root)
    with tempfile.TemporaryDirectory(prefix="course-lexical-batch-") as d:
        stage=Path(d)/"course"
        shutil.copytree(root,stage,ignore=shutil.ignore_patterns("__pycache__",".DS_Store"))
        # Keep the exact pre-edit snapshot, not bytes re-read after staging.
        snapshot={str(p.relative_to(stage)):p.read_bytes() for p in stage.rglob("*")
                  if p.is_file()}
        if load(stage,"manifest.json")!=m or plan(stage,batch)!=planned:
            raise ValueError("Course changed during snapshot")
        compile_lexis.build(stage,check=True)
        changed=build_stage(stage,batch,planned)
        after=report(stage)
        order=sorted(changed-{"manifest.json"})+["manifest.json"]
        original={p:snapshot[p] for p in order}
        if (load(root,"manifest.json")!=m or plan(root,batch)!=planned
                or any((root/p).read_bytes()!=raw for p,raw in original.items())):
            raise ValueError("Course changed while staging")
        if apply:
            installed=[]
            try:
                for p in order:
                    if (root/p).read_bytes()!=original[p]:
                        raise ValueError("Concurrent course change: "+p)
                    _replace(root/p,(stage/p).read_bytes())
                    installed.append(p)
            except BaseException:
                for p in reversed(installed):
                    _replace(root/p,original[p])
                raise
        return {"batch":batch["id"],"applied":bool(apply),
                "new_headwords":after["levels"]["C1"]["cumulative_headwords"]-before["levels"]["C1"]["cumulative_headwords"],
                "new_senses":sum(len(x["items"]) for x in planned),
                "new_packs":len(planned),"changed_files":order,
                "before":before["levels"],"after":after["levels"],
                "warning":"Draft structural validation only; linguistic review and learner pilot still required."}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=ROOT)
    parser.add_argument("--batch",required=True,type=Path)
    parser.add_argument("--apply",action="store_true",help="Install validated draft changes; default is dry run")
    args=parser.parse_args()
    result=run(args.root,json.loads(args.batch.read_bytes()),args.apply)
    print(json.dumps(result,ensure_ascii=False,indent=2))

if __name__=="__main__":
    main()
