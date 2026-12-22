"""Read-only inventory of A0 lexical access, application and delayed paths.

Uses the validated course and expanded guided contracts, not word substring
counts. Does not read profiles, run models, or infer learning/CEFR mastery.
"""
import argparse
import json
from collections import defaultdict
from pathlib import Path

if __package__:
    from .reader import CoursePackage
    from .learning import PracticeCourse
    from .guided_lexical_packs import load_packs,load_all_packs
    from .guided_recipe_skills import COMPOSITION
    from .guided_templates import cardinal_senses
    from .guided_contextual_recall import a0_model_recall_exclusions
    from .a0_pack_practice import A0PackPractice
    from .lexical_completion import headword,policy
    from .a0_lexical_core import authoring_rows
else:
    from reader import CoursePackage
    from learning import PracticeCourse
    from guided_lexical_packs import load_packs,load_all_packs
    from guided_recipe_skills import COMPOSITION
    from guided_templates import cardinal_senses
    from guided_contextual_recall import a0_model_recall_exclusions
    from a0_pack_practice import A0PackPractice
    from lexical_completion import headword,policy
    from a0_lexical_core import authoring_rows


# These describe the authored route, not mastery requirements or CEFR bands.
LAYERS={
    "guided_model":"guided_route",
    "typed_cardinal":"guided_number_atoms",
    "closing_pack":"attached_pack_source",
    "library_pack":"library_pack_source",
    "cardinal_composition":"generative_number_family",
    "missing":"unmapped",
}


def program_breakdown(course,senses,rows,pack_routes,core_schedule):
    """Separate banks, actual teaching groups, and the headword budget."""
    p=policy(course.package.root)
    by_outcome=defaultdict(list)
    for row in rows:
        by_outcome[course.targets[row["sense_id"]]["outcome_id"]].append(row)

    def metrics(subset):
        words={headword(senses[r["sense_id"]],p) for r in subset}
        words.discard(None)
        return {"sense_records":len(subset),"canonical_headwords":len(words),
                "number_records":sum(senses[r["sense_id"]]["pos"]=="number" for r in subset)}

    layer_metrics={layer:metrics([r for r in rows if r["program_layer"]==layer])
                   for layer in LAYERS.values()}
    scheduled={r["pack_id"]:r for r in core_schedule}
    pack_index=defaultdict(list)
    for layer,routes in pack_routes:
        for route in routes.values():
            for pack in route.values():
                counts=defaultdict(int)
                for item in pack["items"]:
                    counts[course.targets[item["target"]]["outcome_id"]]+=1
                for oid,n in counts.items():
                    pack_index[oid].append({"pack_id":pack["id"],"title":pack["title"],
                        "phase":pack["phase"],"program_layer":layer,
                        "core_after_lesson":scheduled.get(pack["id"],{}).get("after_lesson"),
                        "items_in_bank":n,"total_pack_items":len(pack["items"])})

    banks=[]
    for oid,subset in sorted(by_outcome.items()):
        material=course.targets[subset[0]["sense_id"]]["material_id"]
        banks.append({"outcome_id":oid,"bank_title":course.package.material(material)["title"],
            **metrics(subset),
            "introduction_paths":{path:sum(r["introduction_path"]==path for r in subset)
                                  for path in LAYERS},
            "teaching_packs":pack_index[oid]})
    total=metrics(rows)
    return {**total,"target_headwords":p["cumulative_headword_targets"]["A0"],
            "headword_budget_is_authored":total["canonical_headwords"]>=p["cumulative_headword_targets"]["A0"],
            "layers":layer_metrics,"banks":banks,
            "scheduled_core_packs":core_schedule,
            "scheduled_core_pack_metrics":metrics([r for r in rows if r["core_pack"]]),
            "guided_plus_core_pack_metrics":metrics([r for r in rows
                        if r["core_pack"] or r["introduction_path"]=="guided_model"]),
            "manual_extension_pack_metrics":metrics([r for r in rows
                        if r["pack_id"] and not r["core_pack"]]),
            "note":"Layers describe original storage, not automatic scheduling. Headword counts "
                   "are distinct within each layer, not additive. Neither a curated schedule "
                   "nor authored headwords establish independent mastery.",
            "independent_lexical_mastery_established":False}


def inventory(course):
    materials={}
    senses={}
    for sid,target in course.targets.items():
        if target["level"]!="A0" or target["kind"]!="lexical_unit" or target["sense_id"]!=sid:
            continue
        mid=target["material_id"]
        if mid not in materials:
            materials[mid]={s["id"]:s for s in course.package.material(mid)["senses"]}
        senses[sid]=materials[mid][sid]
    core=load_packs(course,level="A0")
    extra=load_packs(course,supplement=True,level="A0")
    all_packs=load_all_packs(course,level="A0")
    core_schedule=authoring_rows(course,all_packs)
    core_senses={sid for row in core_schedule for sid in row["sense_ids"]}
    def index_packs(routes):
        return {item["target"]:p["id"] for packs in routes.values()
                for p in packs.values() for item in p["items"]}
    closing,library=index_packs(core),index_packs(extra)
    practice=A0PackPractice(course)
    pack_cards={}
    for routes in (core,extra):
        for packs in routes.values():
            for pack in packs.values():
                for card in practice.cards(pack):
                    if card.sense in pack_cards:
                        raise ValueError("Duplicate A0 retrieval target")
                    pack_cards[card.sense]="written" if card.written_only else "speech_or_written"
    if not set(practice.overrides)<=set(pack_cards):
        raise ValueError("Unused A0 retrieval override")
    contract=course.guided_skills
    routes={rid for rid in contract.bindings if rid.startswith("a0.")}
    models=defaultdict(list)
    exposed=defaultdict(list)
    applications=defaultdict(set)
    for rid in sorted(routes):
        for step,sid in contract.lexical_models.get(rid,{}).items():
            models[sid].append(step)
        for step,binding in contract.bindings[rid].items():
            for sid in set().union(*(set(v) for v in binding.variants.values())):
                if binding.evidence=="exposure":
                    exposed[sid].append(step)
                elif binding.evidence=="application":
                    applications[sid].add(binding.mode)
    atom={sid for sid in exposed if sid in senses and contract.skills[sid].kind=="cardinal"}
    number_senses=cardinal_senses(course)
    composed={}
    # A composition rule is access to a generative family, not observation
    # of each number. Require both components, a model and an application.
    if exposed.get(COMPOSITION) and applications.get(COMPOSITION):
        for n,s in number_senses.items():
            if 20<n<100 and n%10:
                prerequisites={number_senses[n-n%10]["id"],number_senses[n%10]["id"]}
                if prerequisites<=atom:
                    composed[s["id"]]=sorted(prerequisites)
    if set(models)&(closing.keys()|library.keys()) or atom&(closing.keys()|library.keys()):
        raise ValueError("A0 duplicate explicit introduction path")
    direct=defaultdict(list)
    for card in contract.reviews.values():
        if card.target in senses:
            direct[card.target].append("recognition" if card.options else "production")
    exclusions=a0_model_recall_exclusions(course)
    core_lexicon=json.loads((course.package.root/"authoring/lessons/a0_core_lexicon.json").read_bytes())["entries"]
    receptive={row["lexical_target"] for row in core_lexicon if row["category"]=="receptive"}
    rows=[]
    for sid,s in sorted(senses.items()):
        bank=course.review_tasks.get(sid)
        recall=bool(bank and bank["phase"]=="production" and
            (sid in closing or sid in library or sid in models and sid not in exclusions))
        path=("guided_model" if sid in models else "typed_cardinal" if sid in atom else
              "closing_pack" if sid in closing else "library_pack" if sid in library else
              "cardinal_composition" if sid in composed else "missing")
        rows.append({"sense_id":sid,"expression":s["expression"],"meaning_ru":s["meaning_ru"],
            "phase":course.phase_order[course.targets[sid]["outcome_id"]][0],
            "learning_target":s["learning_target"],"introduction_path":path,
            "program_layer":LAYERS[path],
            "core_pack":sid in core_senses,
            "model_steps":models.get(sid,[]),"cardinal_exposure_steps":exposed.get(sid,[]) if sid in atom else [],
            "pack_id":closing.get(sid) or library.get(sid),
            "initial_pack_retrieval":pack_cards.get(sid),
            "composition_prerequisites":composed.get(sid,[]),
            "guided_application_modes":sorted(applications.get(sid,())),
            "guided_reception_only_goal":sid in receptive,
            "direct_review_modes":sorted(direct.get(sid,())),
            "contextual_written_recall_available":recall,
            "review_bank_available":bank is not None})
    counts={path:sum(r["introduction_path"]==path for r in rows) for path in
            ("guided_model","typed_cardinal","closing_pack","library_pack","cardinal_composition","missing")}
    return {"level":"A0","sense_records":len(rows),
        "nonnumber_sense_records":sum(s["pos"]!="number" for s in senses.values()),
        "introduction_paths":counts,
        "lexical_program":program_breakdown(course,senses,rows,(
            ("attached_pack_source",core),("library_pack_source",extra)),core_schedule),
        "explicit_nonbank_core_entries":[row for row in core_lexicon if row["lexical_target"] is None],
        "missing_introduction_sense_ids":[r["sense_id"] for r in rows if r["introduction_path"]=="missing"],
        "contextual_written_recall_senses":sum(r["contextual_written_recall_available"] for r in rows),
        "initial_pack_retrieval_senses":len(pack_cards),
        "initial_pack_written_only_senses":sum(mode=="written" for mode in pack_cards.values()),
        "model_senses_without_guided_application":[r["sense_id"] for r in rows
            if r["introduction_path"]=="guided_model" and not r["guided_application_modes"]],
        "productive_model_senses_without_spoken_application":[r["sense_id"] for r in rows
            if r["introduction_path"]=="guided_model" and not r["guided_reception_only_goal"]
            and r["learning_target"]=="productive_target" and "spoken_production" not in r["guided_application_modes"]],
        "explicit_guided_application_senses":sum(bool(r["guided_application_modes"]) for r in rows),
        "missing_review_bank_sense_ids":[r["sense_id"] for r in rows if not r["review_bank_available"]],
        "independent_mastery_established":False,"audio_quality_established":False,
        "warning":"Authored access only: core packs can be deferred and extension packs are optional; composed numbers are not individually introduced; application and recall are formative.",
        "senses":rows}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=Path(__file__).resolve().parent)
    parser.add_argument("--output",type=Path,default=None)
    args=parser.parse_args()
    data=inventory(PracticeCourse(CoursePackage(args.root,allow_draft=True)))
    raw=json.dumps(data,ensure_ascii=False,indent=2)+"\n"
    if args.output:
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(raw,encoding="utf-8")
    else:
        print(raw,end="")


if __name__=="__main__":
    main()
