"""Read-only curriculum chronology and exercise inventory, independent of AI/UI.

An outcome's phase position is its thematic allocation, not proof of mastery.
Recommended backgrounds are warnings; only explicitly declared hard
prerequisites are enforceable. Never silently reorder an authored route.
"""
from pathlib import Path
import argparse
import json
if __package__:
    from .reader import CoursePackage
    from .learning import PracticeCourse,LEVEL_ORDER
    from .lesson_planner import LessonPlan,route_registry
else:
    from reader import CoursePackage
    from learning import PracticeCourse,LEVEL_ORDER
    from lesson_planner import LessonPlan,route_registry

def chronology(course):
    positions={}
    phases=[]
    for li,level in enumerate(LEVEL_ORDER):
        for pi,phase in enumerate(course.trajectory[level]):
            phases.append((level,phase))
            for oi,oid in enumerate(phase["outcomes"]):
                positions[oid]=(li,pi,oi)
    if set(positions)!={o["id"] for o in course.package.outcomes()}:
        raise ValueError("Incomplete curriculum chronology")
    warnings=[]
    hard_violations=[]
    edges={"recommended":0,"hard":0}
    hard={}
    for oid in positions:
        policy=course.package.outcome(oid)["policy"]
        hard[oid]=tuple(policy["hard_prerequisites"])
        for kind,key in (("recommended","recommended_prior_outcomes"),("hard","hard_prerequisites")):
            for prior in policy[key]:
                edges[kind]+=1
                if prior not in positions:
                    raise ValueError("Unknown curriculum dependency: "+prior)
                if positions[prior]>=positions[oid]:
                    row={"prior":prior,"outcome":oid,"prior_position":positions[prior],
                         "outcome_position":positions[oid]}
                    (warnings if kind=="recommended" else hard_violations).append(row)
    registry=route_registry(course)
    plans={}
    for level,phase in phases:
        if (level,phase["id"]) in registry:
            plans[(level,phase["id"])]=LessonPlan(course,level,phase["id"])
    by_outcome={oid:set() for oid in positions}
    review_by_outcome={oid:set() for oid in positions}
    for target in course.targets.values():
        oid=target["outcome_id"]
        by_outcome[oid].update(task["id"] for task in target["tasks"])
        review=course.review_tasks.get(target["id"])
        if review:
            review_by_outcome[oid].add(review["id"])
    report=[]
    for level,phase in phases:
        outcomes=phase["outcomes"]
        plan=plans.get((level,phase["id"]))
        mapped=set()
        directly_linked=set()
        if plan:
            for lesson in plan.lessons:
                mapped.update(lesson["outcomes"])
                for step in lesson["steps"]:
                    if step["kind"]=="conversation":
                        directly_linked.add(step["task_id"])
        report.append({"level":level,"phase":phase["id"],"title":phase["title"],
            "outcomes":len(outcomes),"guided_mapped_outcomes":len(mapped),
            "guided_unmapped_outcomes":[oid for oid in outcomes if oid not in mapped],
            "guided_lessons":len(plan.lessons) if plan else 0,
            "guided_steps":len(plan.steps) if plan else 0,
            "bank_tasks":len(set().union(*(by_outcome[oid] for oid in outcomes))),
            "lexical_review_tasks":len(set().union(*(review_by_outcome[oid] for oid in outcomes))),
            "explicit_bank_case_links":sorted(directly_linked)})
    return {"course_version":course.version,"outcome_count":len(positions),
            "phase_count":len(phases),"dependency_edges":edges,
            "recommended_order_warnings":warnings,"hard_order_violations":hard_violations,
            "phases":report,
            "limits":"Inventory only. Mapped outcomes, available bank tasks and direct links do not prove mastery or full curriculum integration."}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=Path(__file__).resolve().parent)
    args=parser.parse_args()
    report=chronology(PracticeCourse(CoursePackage(args.root,allow_draft=True)))
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return 1 if report["hard_order_violations"] else 0

if __name__=="__main__":
    raise SystemExit(main())
