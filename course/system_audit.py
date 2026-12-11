"""Integrated draft course/planner audit, with per-outcome traceability.

No learner DB, models, audio playback or cloud calls. The temporary stores
test declared runtime contracts, not actual devices or learning quality.
"""
from collections import Counter,defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import json
if __package__:
    from .course_session import CourseSession
    from .curriculum_audit import chronology
    from .lesson_planner import LessonPlan,route_registry,input_mode
    from .guided_alignment import load_alignment
    from .audio_assets import recording_queue
    from .reviewed_audio import ReviewedAudio
    from .validate import load
    from .voice_practice import FORMATIVE_CAPABILITIES
else:
    from course_session import CourseSession
    from curriculum_audit import chronology
    from lesson_planner import LessonPlan,route_registry,input_mode
    from guided_alignment import load_alignment
    from audio_assets import recording_queue
    from reviewed_audio import ReviewedAudio
    from validate import load
    from voice_practice import FORMATIVE_CAPABILITIES

def audit(root,*,audio=None,capture_limit=60):
    root=Path(root).resolve()
    with TemporaryDirectory(prefix="course-audit-") as tmp:
        session=CourseSession(Path(tmp)/"audit.sqlite",root,allow_draft=True,
            capabilities=("written_response",*FORMATIVE_CAPABILITIES,
                          *(("playback_log","action_response") if audio else ())),
            audio=audio,formative_voice=True,capture_limit_seconds=capture_limit)
        return inspect_session(session)

def inspect_session(session):
    course=session.practice.course
    package=course.package
    manifest=load(package.root,"manifest.json")
    sequence=chronology(course)
    registry=route_registry(course)
    alignment=load_alignment(course)
    lessons_by_outcome=defaultdict(list)
    case_links=defaultdict(list)
    steps=[]
    routes=[]
    for level,phase in registry:
        plan=LessonPlan(course,level,phase)
        routes.append({"level":level,"phase":phase,"route_id":plan.route_id,
                       "digest":plan.digest,"base_digest":plan.base_digest})
        for lesson in plan.lessons:
            for oid in lesson["outcomes"]:
                lessons_by_outcome[oid].append(lesson["id"])
            for step in lesson["steps"]:
                link=step.get("task_id") if step["kind"]=="conversation" else None
                if link:
                    oid=course.targets[step["target"]]["outcome_id"]
                    case_links[oid].append(link)
                bound=alignment.get(plan.route_id,{}).get(step["id"])
                steps.append({"route_id":plan.route_id,"lesson_id":lesson["id"],
                    "step_id":step["id"],"kind":step["kind"],"input":input_mode(step),
                    "lesson_outcomes":list(lesson["outcomes"]),
                    "explicit_case":link,"lexical_target":bound["target"] if bound else None,
                    "step_alignment":"explicit_case" if link else "lexical_exposure" if bound else "lesson_scope_only",
                    "acoustic_evidence":False})
    materials={m["id"]:m for m in package.list_materials()}
    by_outcome=defaultdict(list)
    for target in course.targets.values():
        by_outcome[target["outcome_id"]].append(target)
    rows=[]
    task_ids=set()
    reviews=set()
    runtime_missing=Counter()
    for phase in sequence["phases"]:
        level=phase["level"]
        for oid in next(p["outcomes"] for p in course.trajectory[level] if p["id"]==phase["phase"]):
            item=package.outcome(oid)
            outcome,policy=item["outcome"],item["policy"]
            targets=by_outcome[oid]
            tasks=[]
            for target in targets:
                for t in target["tasks"]:
                    tid=t["id"]
                    if tid in task_ids:
                        raise ValueError("Duplicate practice task ownership: "+tid)
                    task_ids.add(tid)
                    if target["text_ready"]:
                        # Declared text contract, not model accuracy.
                        missing=[] if "written_response" in session.practice.capabilities else ["written_response"]
                    else:
                        missing=session.practice.task_readiness(tid)["missing"]
                    runtime_missing.update(missing)
                    tasks.append({"id":tid,"target":target["id"],"modality":t["modality"],
                                  "phase":t.get("phase"),"availability":t.get("availability"),
                                  "missing":missing})
                review=course.review_tasks.get(target["id"])
                if review:
                    reviews.add(review["id"])
            diagnostics={}
            for stage in ("initial","delayed"):
                tid=session.catalog.task_id(oid,stage)
                public=session.catalog.public_task(tid)
                ready=session.diagnostics.readiness(oid,stage)
                diagnostics[stage]={"task_id":tid,"modality":public["modality"],
                    "requirements":public["requirements"],"clip_id":public["clip_id"],**ready}
            if diagnostics["initial"]["modality"]!=diagnostics["delayed"]["modality"]:
                raise ValueError("Diagnostic modality mismatch: "+oid)
            rows.append({"outcome_id":oid,"level":level,"phase":phase["phase"],"domain":outcome["domain"],
                "statement":outcome["statement"],"expected_modalities":outcome["modalities"],
                "content_status":outcome["status"],"descriptor_status":outcome["descriptor_mapping_status"],
                "policy_status":policy["review_status"],
                "required_evidence":policy["required_evidence"],"hard_prerequisites":policy["hard_prerequisites"],
                "materials":[{"id":mid,"kind":materials[mid]["kind"],"review":materials[mid]["review_status"]} for mid in outcome["materials"]],
                "guided_lessons":lessons_by_outcome[oid],"guided_case_links":case_links[oid],
                "practice_tasks":tasks,"diagnostics":diagnostics})
    clips=recording_queue(package.root)["jobs"]
    reviewed=session.practice.audio
    missing_clips=[{"id":j["clip_id"],"level":j["level"],"task_id":j["task_id"],
                    "source_kind":j["source_kind"]} for j in clips
                   if not reviewed or not reviewed.available(j["clip_id"],j["task_id"])]
    gates=[{"level":level,"gate":gate,"status":record["status"]} for level,gs in manifest["release_gates"].items()
           for gate,record in gs.items() if record["status"]!="passed"]
    levels={}
    for level in course.trajectory:
        group=[r for r in rows if r["level"]==level]
        levels[level]={"outcomes":len(group),"mapped_guided":sum(bool(r["guided_lessons"]) for r in group),
            "validated":sum(r["content_status"]=="validated" for r in group),
            "diagnostic_pairs":len(group),"routable_pairs":sum(all(d["ready"] for d in r["diagnostics"].values()) for r in group),
            "practice_tasks":sum(len(r["practice_tasks"]) for r in group),
            "blocked_practice_tasks":sum(bool(t["missing"]) for r in group for t in r["practice_tasks"])}
    blockers={
        "manifest_unreleased":manifest["status"]!="released",
        "unpassed_gates":len(gates),
        "unvalidated_outcomes":sum(r["content_status"]!="validated" for r in rows),
        "unreviewed_materials":sum(m["review_status"]!="reviewed" for m in materials.values()),
        "unreviewed_outcome_policy":sum(r["policy_status"]!="reviewed" for r in rows),
        "unreviewed_descriptor_mapping":sum(r["descriptor_status"]!="reviewed" for r in rows),
        "missing_guided_phases":len(sequence["phases"])-len(routes),
        "unmapped_guided_outcomes":sum(not r["guided_lessons"] for r in rows),
        "unbound_guided_steps":sum(s["step_alignment"]=="lesson_scope_only" for s in steps),
        "hard_order_violations":len(sequence["hard_order_violations"]),
        "missing_reviewed_audio":len(missing_clips),
        "blocked_practice_tasks":sum(l["blocked_practice_tasks"] for l in levels.values()),
        "blocked_diagnostic_pairs":sum(l["diagnostic_pairs"]-l["routable_pairs"] for l in levels.values()),
        # These need separate explicit evidence, not merely a structural pass.
        "learner_pilot_gate_unpassed":sum(gs["learner_pilot"]["status"]!="passed" for gs in manifest["release_gates"].values()),
    }
    summary={"course_version":course.version,"manifest_sha256":course.manifest_hash,
        "scope":"all registered course outcomes and guided routes; declared readiness only, no actual learner/device run",
        "outcomes":len(rows),"materials":len(materials),"phases":len(sequence["phases"]),
        "guided_routes":len(routes),"guided_steps":len(steps),
        "practice_tasks":len(task_ids),"lexical_review_tasks":len(reviews),
        "diagnostic_pairs":len(rows),"audio_jobs":len(clips),"reviewed_audio_available":len(clips)-len(missing_clips),
        "practice_missing_requirements":dict(sorted(runtime_missing.items())),
        "diagnostic_modalities":dict(Counter(r["diagnostics"]["initial"]["modality"] for r in rows)),
        "guided_step_types":dict(Counter(s["kind"] for s in steps)),
        "levels":levels,"blockers":blockers,"release_ready":not any(blockers.values()),
        "recommended_order_warnings":len(sequence["recommended_order_warnings"]),
        "capabilities":sorted(session.practice.capabilities),
        "capture_limit_seconds":session.practice.capture_limit_seconds}
    return {"summary":summary,"outcomes":rows,"routes":routes,"guided_steps":steps,
            "missing_audio":missing_clips,"unpassed_gates":gates,"chronology":sequence}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=Path(__file__).resolve().parent)
    parser.add_argument("--asset-root",type=Path)
    parser.add_argument("--reviewed-index",type=Path)
    parser.add_argument("--capture-limit",type=int,default=60)
    parser.add_argument("--summary",action="store_true")
    parser.add_argument("--require-ready",action="store_true",
                        help="fail closed when integrated readiness is not established")
    args=parser.parse_args()
    if bool(args.asset_root)!=bool(args.reviewed_index):
        parser.error("Both audio paths are required")
    audio=ReviewedAudio(args.root,args.asset_root,json.loads(args.reviewed_index.read_bytes())) if args.asset_root else None
    result=audit(args.root,audio=audio,capture_limit=args.capture_limit)
    print(json.dumps(result["summary"] if args.summary else result,ensure_ascii=False,indent=2))
    return int(args.require_ready and not result["summary"]["release_ready"])

if __name__=="__main__":
    raise SystemExit(main())
