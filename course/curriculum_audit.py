"""Read-only curriculum chronology and exercise inventory, independent of AI/UI.

An outcome's phase position is its thematic allocation, not proof of mastery.
Recommended backgrounds are warnings; only explicitly declared hard
prerequisites are enforceable. Never silently reorder an authored route.
"""
from pathlib import Path
import argparse
import json
if __package__:
    from .trajectory import dependency_chronology
    from .validate import read
    from .reader import CoursePackage
    from .learning import PracticeCourse,LEVEL_ORDER
    from .lesson_planner import LessonPlan,route_registry
else:
    from trajectory import dependency_chronology
    from validate import read
    from reader import CoursePackage
    from learning import PracticeCourse,LEVEL_ORDER
    from lesson_planner import LessonPlan,route_registry

def chronology(course):
    phases=[(level,phase) for level in LEVEL_ORDER for phase in course.trajectory[level]]
    policies={o["id"]:course.package.outcome(o["id"])["policy"] for o in course.package.outcomes()}
    dependencies=dependency_chronology(course.package.root,course.trajectory,policies,read)
    registry=route_registry(course)
    plans={}
    for level,phase in phases:
        if (level,phase["id"]) in registry:
            plans[(level,phase["id"])]=LessonPlan(course,level,phase["id"])
    by_outcome={oid:set() for oid in policies}
    review_by_outcome={oid:set() for oid in policies}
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
    return {"course_version":course.version,"outcome_count":len(policies),
            "phase_count":len(phases),**dependencies,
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
