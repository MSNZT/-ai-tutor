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
    from .a1_extension_audit import inventory as a1_extensions
    from .lexical_completion import report as lexical_completion_report
    from .guided_response_policy import load_rules,check_rule_coverage
    from .guided_reduction_policy import load_policy as load_reduction_policy, validate_policy as validate_reduction_policy
    from .guided_boards import load_boards,check_boards
    from .guided_presentation import load_presentation,check_coverage,load_step_presentation,check_step_presentation
    from .audio_assets import recording_queue
    from .reviewed_audio import ReviewedAudio
    from .synthesized_audio import SynthesizedPracticeAudio
    from .validate import load
    from .voice_practice import FORMATIVE_CAPABILITIES
else:
    from course_session import CourseSession
    from curriculum_audit import chronology
    from lesson_planner import LessonPlan,route_registry,input_mode
    from guided_alignment import load_alignment
    from a1_extension_audit import inventory as a1_extensions
    from lexical_completion import report as lexical_completion_report
    from guided_response_policy import load_rules,check_rule_coverage
    from guided_reduction_policy import load_policy as load_reduction_policy, validate_policy as validate_reduction_policy
    from guided_boards import load_boards,check_boards
    from guided_presentation import load_presentation,check_coverage,load_step_presentation,check_step_presentation
    from audio_assets import recording_queue
    from reviewed_audio import ReviewedAudio
    from synthesized_audio import SynthesizedPracticeAudio
    from validate import load
    from voice_practice import FORMATIVE_CAPABILITIES

def audit(root,*,audio=None,capture_limit=60,plan_synthesis=False):
    root=Path(root).resolve()
    # A declared recipe is not a successful actual render.
    def no_render(_):
        raise RuntimeError("Structural audit never renders audio")
    synthesized=SynthesizedPracticeAudio(root,no_render) if plan_synthesis else None
    with TemporaryDirectory(prefix="course-audit-") as tmp:
        session=CourseSession(Path(tmp)/"audit.sqlite",root,allow_draft=True,
            capabilities=("written_response",*FORMATIVE_CAPABILITIES,
                          *(("playback_log","action_response") if audio or synthesized else ())),
            audio=audio,synthesized_audio=synthesized,formative_voice=True,capture_limit_seconds=capture_limit)
        return inspect_session(session)

def inspect_session(session):
    if __package__:
        from .bridge_acceptance import inventory as bridge_pilot_inventory
    else:
        from bridge_acceptance import inventory as bridge_pilot_inventory
    course=session.practice.course
    package=course.package
    manifest=load(package.root,"manifest.json")
    sequence=chronology(course)
    registry=route_registry(course)
    alignment=load_alignment(course)
    skills=course.guided_skills
    lessons_by_outcome=defaultdict(list)
    case_links=defaultdict(list)
    direct_steps=defaultdict(list)
    steps=[]
    routes=[]
    plans=[]
    for level,phase in registry:
        plan=LessonPlan(course,level,phase)
        plans.append(plan)
        routes.append({"level":level,"phase":phase,"route_id":plan.route_id,
                       "digest":plan.digest,"base_digest":plan.base_digest,
                       "content_digest":plan.content_digest,"supplement_digest":plan.supplement_digest,
                       "addendum_digests":plan.addendum_digests})
        for lesson in plan.lessons:
            for oid in lesson["outcomes"]:
                lessons_by_outcome[oid].append(lesson["id"])
            for step in lesson["steps"]:
                link=step.get("task_id") if step["kind"]=="conversation" else None
                if link:
                    oid=course.targets[step["target"]]["outcome_id"]
                    case_links[oid].append(link)
                bound=alignment.get(plan.route_id,{}).get(step["id"])
                binding=skills.bindings.get(plan.route_id,{}).get(step["id"])
                dialogue=skills.conversations.get(plan.route_id,{}).get(step["id"])
                components=dialogue.components if dialogue else ()
                direct=defaultdict(set)
                if binding:
                    for skill_id in set().union(*binding.variants.values()):
                        direct[skills.skills[skill_id].outcome].add(binding.evidence)
                if bound:
                    direct[course.targets[bound["target"]]["outcome_id"]].add("exposure")
                if link and components:
                    direct[course.targets[step["target"]]["outcome_id"]].add("application")
                for oid,kinds in direct.items():
                    direct_steps[oid].append({"step_id":step["id"],"route_id":plan.route_id,
                        "evidence":sorted(kinds),"mode":binding.mode if binding else "spoken_production"})
                steps.append({"route_id":plan.route_id,"lesson_id":lesson["id"],
                    "step_id":step["id"],"kind":step["kind"],"input":input_mode(step),
                    "lesson_outcomes":list(lesson["outcomes"]),
                    "explicit_case":link,"lexical_target":bound["target"] if bound else None,
                    "conversation_components":[{"id":component.id,"learner_turn":component.turn}
                                               for component in components],
                    "step_alignment":"explicit_case" if link else "lexical_exposure" if bound else
                                     "explicit_skill" if binding else "lesson_scope_only",
                    "skill_alignment":None if binding is None else {
                        "mode":binding.mode,"evidence":binding.evidence,
                        "skills":sorted(set().union(*binding.variants.values())),
                        "context_skills":list(binding.context)},
                    "acoustic_evidence":False})
    presentation=load_presentation(package.root)
    if presentation:
        check_coverage(presentation,plans)
    patches=load_step_presentation(package.root)
    check_step_presentation(patches,plans)
    check_boards(load_boards(package.root),plans,patches)
    check_rule_coverage(load_rules(package.root),plans)
    reduction_rules=validate_reduction_policy(load_reduction_policy(package.root),plans,skills.bindings)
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
                "guided_direct_steps":direct_steps[oid],
                "guided_direct_exposure":any("exposure" in s["evidence"] for s in direct_steps[oid]),
                "guided_direct_application":any("application" in s["evidence"] for s in direct_steps[oid]),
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
            "direct_guided":sum(bool(r["guided_direct_steps"]) for r in group),
            "direct_exposure":sum(r["guided_direct_exposure"] for r in group),
            "direct_application":sum(r["guided_direct_application"] for r in group),
            "validated":sum(r["content_status"]=="validated" for r in group),
            "diagnostic_pairs":len(group),"routable_pairs":sum(all(d["ready"] for d in r["diagnostics"].values()) for r in group),
            "practice_tasks":sum(len(r["practice_tasks"]) for r in group),
            "blocked_practice_tasks":sum(bool(t["missing"]) for r in group for t in r["practice_tasks"])}
    extensions=a1_extensions(course)
    a2_extensions=a1_extensions(course,"A2")
    if __package__:
        from .guided_transfer import load_transfer
        from .free_talk_a1 import load_topics
    else:
        from guided_transfer import load_transfer
        from free_talk_a1 import load_topics
    b1_transfer=load_transfer(course,"B1")
    b2_transfer=load_transfer(course,"B2")
    c1_transfer=load_transfer(course,"C1")
    b1_extensions=a1_extensions(course,"B1")
    b2_extensions=a1_extensions(course,"B2")
    c1_extensions=a1_extensions(course,"C1")
    b2_extensions["dual_source_listening_tasks"]=sum(t["kind"]=="listening" and "written_source" in t for ts in b2_transfer.values() for t in ts)
    b1_extensions["dual_source_listening_tasks"]=sum(t["kind"]=="listening" and "written_source" in t for ts in b1_transfer.values() for t in ts)
    lexical_completion=lexical_completion_report(package.root)
    lexical_completion.pop("headwords")
    blockers={
        **{level.lower()+"_lexical_headword_gap":row["gap"]
           for level,row in lexical_completion["levels"].items()},
        "b2_productive_headword_gap":lexical_completion["b2_productive_gap"],
        "a1_missing_lexical_introductions":len(extensions["missing_introduction_sense_ids"]),
        "a2_missing_lexical_introductions":len(a2_extensions["missing_introduction_sense_ids"]),
        "b1_missing_lexical_introductions":len(b1_extensions["missing_introduction_sense_ids"]),
        "b2_missing_lexical_introductions":len(b2_extensions["missing_introduction_sense_ids"]),
        "c1_missing_lexical_introductions":len(c1_extensions["missing_introduction_sense_ids"]),
        "manifest_unreleased":manifest["status"]!="released",
        "unpassed_gates":len(gates),
        "unvalidated_outcomes":sum(r["content_status"]!="validated" for r in rows),
        "unreviewed_materials":sum(m["review_status"]!="reviewed" for m in materials.values()),
        "unreviewed_outcome_policy":sum(r["policy_status"]!="reviewed" for r in rows),
        "unreviewed_descriptor_mapping":sum(r["descriptor_status"]!="reviewed" for r in rows),
        "missing_guided_phases":len(sequence["phases"])-len(routes),
        "unmapped_guided_outcomes":sum(not r["guided_lessons"] for r in rows),
        "mapped_without_direct_step":sum(bool(r["guided_lessons"]) and not r["guided_direct_steps"] for r in rows),
        "mapped_without_direct_application":sum(bool(r["guided_lessons"]) and not r["guided_direct_application"] for r in rows),
        "unbound_guided_steps":sum(s["step_alignment"]=="lesson_scope_only" for s in steps),
        "unbound_conversation_components":sum(s["explicit_case"] is not None and not s["conversation_components"]
                                            for s in steps),
        "hard_order_violations":len(sequence["hard_order_violations"]),
        "unreviewed_reverse_recommendations":len(sequence["unreviewed_reverse_recommendations"]),
        "missing_reviewed_audio":len(missing_clips),
        "blocked_practice_tasks":sum(l["blocked_practice_tasks"] for l in levels.values()),
        "blocked_diagnostic_pairs":sum(l["diagnostic_pairs"]-l["routable_pairs"] for l in levels.values()),
        # These need separate explicit evidence, not merely a structural pass.
        "learner_pilot_gate_unpassed":sum(gs["learner_pilot"]["status"]!="passed" for gs in manifest["release_gates"].values()),
    }
    # Separate intentional rehearsal from other gaps without weakening release gates.
    no_application=[r for r in rows if r["guided_lessons"] and not r["guided_direct_application"]]
    rehearsal_only=sorted(r["outcome_id"] for r in no_application if any(
        s["mode"]=="phonetic_rehearsal" and "exposure" in s["evidence"]
        for s in r["guided_direct_steps"]))
    other_gaps=sorted(r["outcome_id"] for r in no_application if r["outcome_id"] not in rehearsal_only)
    summary={"course_version":course.version,"manifest_sha256":course.manifest_hash,
        "scope":"all registered course outcomes and guided routes; declared readiness only, no actual learner/device run",
        "outcomes":len(rows),"materials":len(materials),"phases":len(sequence["phases"]),
        "guided_routes":len(routes),"guided_steps":len(steps),
        "guided_skills":len(skills.skills),"guided_bank_review_tasks":len(skills.reviews),
        "guided_reduction_rules":len(reduction_rules),
        "practice_tasks":len(task_ids),"lexical_review_tasks":len(reviews),
        "lexical_completion":lexical_completion,
        "diagnostic_pairs":len(rows),"audio_jobs":len(clips),"reviewed_audio_available":len(clips)-len(missing_clips),
        "a0_reserve_tasks":sum(len(session.catalog.stage_task_ids(o["outcome_id"],stage))-1
                               for o in rows if o["level"]=="A0" for stage in ("initial","delayed")),
        "a0_reserve_recordings":sum(j["source_kind"]=="recovery" for j in clips),
        "synthesis_recipes_available":sum(bool(session.practice.synthesized_audio and session.practice.synthesized_audio.available(j["clip_id"],j["task_id"])) for j in clips),
        "synthesis_mode":"declared_formative_recipes_only" if session.practice.synthesized_audio else "not_configured",
        "practice_missing_requirements":dict(sorted(runtime_missing.items())),
        "diagnostic_modalities":dict(Counter(r["diagnostics"]["initial"]["modality"] for r in rows)),
        "guided_step_types":dict(Counter(s["kind"] for s in steps)),
        "levels":levels,"blockers":blockers,"release_ready":not any(blockers.values()),
        "direct_application_gaps":{"phonetic_rehearsal_only":rehearsal_only,
                                   "other_without_application":other_gaps},
        "recommended_order_warnings":len(sequence["recommended_order_warnings"]),
        "reviewed_reverse_recommendations":len(sequence["reviewed_reverse_recommendations"]),
        "capabilities":sorted(session.practice.capabilities),
        "capture_limit_seconds":session.practice.capture_limit_seconds,
        "a0_bridge_pilot":bridge_pilot_inventory(package.root),
        "a1_formative_extensions":extensions,
        "a2_formative_extensions":a2_extensions,
        "b1_formative_extensions":b1_extensions,
        "c1_formative_extensions":{**c1_extensions,"open_conversation_topics":len(load_topics(course,"C1")),
            "transfer_phases":sum(bool(ts) for ts in c1_transfer.values()),
            "transfer_listening_tasks":sum(t["kind"]=="listening" for ts in c1_transfer.values() for t in ts),
            "transfer_writing_tasks":sum(t["kind"]=="writing" for ts in c1_transfer.values() for t in ts),
            "mapped_listening_without_direct_audio_application":sum(
                r["level"]=="C1" and r["domain"]=="listening" and bool(r["guided_lessons"])
                and not any("application" in s["evidence"] and s["mode"]=="synthesized_listening"
                            for s in r["guided_direct_steps"]) for r in rows)},
        "b2_formative_extensions":{**b2_extensions,"open_conversation_topics":len(load_topics(course,"B2")),
            "transfer_phases":sum(bool(ts) for ts in b2_transfer.values()),
            "transfer_listening_tasks":sum(t["kind"]=="listening" for ts in b2_transfer.values() for t in ts),
            "transfer_writing_tasks":sum(t["kind"]=="writing" for ts in b2_transfer.values() for t in ts),
            "mapped_listening_without_direct_audio_application":sum(
                r["level"]=="B2" and r["domain"]=="listening" and bool(r["guided_lessons"])
                and not any("application" in s["evidence"] and s["mode"]=="synthesized_listening"
                            for s in r["guided_direct_steps"]) for r in rows)}}
    return {"summary":summary,"outcomes":rows,"routes":routes,"guided_steps":steps,
            "guided_skills":[{"id":sid,"kind":skill.kind,"outcome":skill.outcome,
                              "requires":list(skill.requires)} for sid,skill in sorted(skills.skills.items())],
            "guided_bank_reviews":[{"task_id":card.task,"target":card.target,
                                    "requires":list(card.requires)} for card in skills.reviews.values()],
            "missing_audio":missing_clips,"unpassed_gates":gates,"chronology":sequence}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=Path(__file__).resolve().parent)
    parser.add_argument("--asset-root",type=Path)
    parser.add_argument("--reviewed-index",type=Path)
    parser.add_argument("--capture-limit",type=int,default=60)
    parser.add_argument("--summary",action="store_true")
    parser.add_argument("--plan-synthesis",action="store_true",help="Include declared formative TTS recipes without rendering or awarding review evidence")
    parser.add_argument("--require-ready",action="store_true",
                        help="fail closed when integrated readiness is not established")
    args=parser.parse_args()
    if bool(args.asset_root)!=bool(args.reviewed_index):
        parser.error("Both audio paths are required")
    audio=ReviewedAudio(args.root,args.asset_root,json.loads(args.reviewed_index.read_bytes())) if args.asset_root else None
    result=audit(args.root,audio=audio,capture_limit=args.capture_limit,plan_synthesis=args.plan_synthesis)
    print(json.dumps(result["summary"] if args.summary else result,ensure_ascii=False,indent=2))
    return int(args.require_ready and not result["summary"]["release_ready"])

if __name__=="__main__":
    raise SystemExit(main())
