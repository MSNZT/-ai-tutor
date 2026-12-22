"""Read-only synthesis and bounded next-action advice for draft V2.

Practice, independent diagnostics and delayed evidence are not interchangeable.
No auto-level promotion, no fabricated mastery, no score averaged across skills.
Two stores are read separately: recommendations are not atomic reservations.
"""
from datetime import datetime
if __package__:
    from .learning import PracticeStore, LEVEL_ORDER, check_profile, successful, parse
    from .unified_diagnostics import UnifiedExposureStore
    from .grammar_diagnostics import MIN_DELAY, utc, stamp
    from .a0_recovery import valid_pair,plan as recovery_plan
else:
    from learning import PracticeStore, LEVEL_ORDER, check_profile, successful, parse
    from unified_diagnostics import UnifiedExposureStore
    from grammar_diagnostics import MIN_DELAY, utc, stamp
    from a0_recovery import valid_pair,plan as recovery_plan

def independent_candidate(row):
    return bool(row and row["completed_at"] and row["response_present"] and
                row["rating"]=="demonstrated" and row["assisted"]==0 and not row["technical_failure"])

def observation_state(row):
    if row is None:
        return "not_attempted"
    if row["completed_at"] is None:
        return "in_progress"
    if row["technical_failure"] or not row["response_present"] or row["rating"]=="ungraded":
        return "ungraded"
    if row["assisted"]:
        return "assisted"
    return row["rating"]

class LearnerModel:
    """Provider-neutral view; retains neither response text nor acoustic artifacts."""
    def __init__(self,practice,diagnostics):
        if not isinstance(practice,PracticeStore) or not isinstance(diagnostics,UnifiedExposureStore):
            raise TypeError("PracticeStore and UnifiedExposureStore required")
        if (practice.course.version,practice.course.manifest_hash)!=(diagnostics.diagnostic.version,diagnostics.diagnostic.manifest_hash):
            raise ValueError("Learner sources pinned to different course revisions")
        self.practice=practice
        self.diagnostics=diagnostics
        self.course=practice.course
        self.outcomes={o["id"]:o for o in self.course.package.outcomes()}
        self.targets_by_outcome={}
        for t in self.course.targets.values():
            self.targets_by_outcome.setdefault(t["outcome_id"],[]).append(t)
    def snapshot(self,profile,*,at=None):
        check_profile(profile)
        now=utc(at if at is not None else self.diagnostics.clock())
        p=self.practice.observation_snapshot(profile)
        rows=self.diagnostics.observation_snapshot(profile)
        diagnostic_rows={}
        diagnostic_history={}
        for r in rows:
            diagnostic_rows.setdefault(r["outcome"],{})[r["stage"]]=r
            diagnostic_history.setdefault(r["outcome"],[]).append(r)
        active_practice=[r for group in p["attempts"].values() for r in group if r["completed_at"] is None]
        active_diagnostic=[r for r in rows if r["completed_at"] is None]
        result={}
        for oid,o in self.outcomes.items():
            targets=self.targets_by_outcome.get(oid,[])
            target_status=[]
            for t in targets:
                tid=t["id"]
                attempts=p["attempts"].get(tid,[])
                # Initial completion requires positive independent practice on
                # every initial task; later review failures do not erase history.
                initial=[r for r in attempts if r["purpose"]!="scheduled_review"]
                completed=all(successful(next((r for r in reversed(initial) if r["task"]==task["id"]),None))
                              for task in t["tasks"])
                last=next((r for r in reversed(attempts) if r["completed_at"] is not None),None)
                needs_review=bool(last and not successful(last))
                target_status.append({"target":tid,"sense":t["sense_id"] is not None,
                    "introduced":tid in p["taught"] or bool(attempts),"initial_complete":completed,
                    "latest_rating":last["rating"] if last else None,"needs_attention":needs_review,
                    "runtime_blocked":not self.practice.target_ready(tid)})
            states=diagnostic_rows.get(oid,{})
            initial=states.get("initial")
            delayed=states.get("delayed")
            due=None
            recovery_enabled=len(self.diagnostics.diagnostic.stage_task_ids(oid,"delayed"))>1
            if (initial and initial["completed_at"] and initial["response_present"] and delayed is None
                    and (not recovery_enabled or independent_candidate(initial))):
                due=parse(initial["completed_at"])+MIN_DELAY
            paired=valid_pair(initial,delayed,MIN_DELAY)
            complete=bool(target_status) and all(t["initial_complete"] for t in target_status)
            attention=any(t["needs_attention"] for t in target_status)
            initial_state=observation_state(initial)
            delayed_state=observation_state(delayed)
            def stage_readiness(stage,row):
                task_id=row["task"] if row and row["completed_at"] is None else None
                if task_id is None and recovery_enabled:
                    decision=recovery_plan(self.diagnostics.diagnostic,oid,stage,diagnostic_history.get(oid,()),now,MIN_DELAY)
                    task_id=decision["task_id"] if decision else None
                return self.diagnostics.readiness(oid,stage,task_id=task_id)
            if initial_state in ("partial","not_demonstrated") or delayed_state in ("partial","not_demonstrated"):
                attention=True
            result[oid]={"outcome_id":oid,"level":o["level"],"domain":o["domain"],
                "practice":{"targets":len(target_status),"introduced":sum(t["introduced"] for t in target_status),
                    "initial_complete":sum(t["initial_complete"] for t in target_status),
                    "runtime_blocked":sum(t["runtime_blocked"] for t in target_status),
                    "all_initial_complete":complete,"attention_targets":[t["target"] for t in target_status if t["needs_attention"]],
                    "sense_targets":sum(t["sense"] for t in target_status)},
                "diagnostic":{"initial":initial_state,"delayed":delayed_state,
                    "initial_positive_candidate":independent_candidate(initial),
                    "delayed_positive_candidate":independent_candidate(delayed) and (not recovery_enabled or paired),
                    "paired_positive_candidate":paired,
                    "delayed_due_at":stamp(due) if due else None,
                    "delayed_due":bool(due and now>=due),
                    "initial_readiness":stage_readiness("initial",initial),
                    "delayed_readiness":stage_readiness("delayed",delayed),
                    "initial_dimensions":initial["dimension_ratings"] if initial else None,
                    "delayed_dimensions":delayed["dimension_ratings"] if delayed else None},
                "needs_attention":attention,"mastery_status":"not_validated"}
        bands={}
        for item in result.values():
            domain=bands.setdefault(item["level"],{}).setdefault(item["domain"],
                {"outcomes":0,"practice_complete":0,"initial_positive_candidates":0,
                 "paired_positive_candidates":0,"needs_attention":0,"runtime_blocked_diagnostics":0})
            domain["outcomes"]+=1
            domain["practice_complete"]+=item["practice"]["all_initial_complete"]
            domain["initial_positive_candidates"]+=item["diagnostic"]["initial_positive_candidate"]
            domain["paired_positive_candidates"]+=item["diagnostic"]["paired_positive_candidate"]
            domain["needs_attention"]+=item["needs_attention"]
            domain["runtime_blocked_diagnostics"]+=not (item["diagnostic"]["initial_readiness"]["ready"] and item["diagnostic"]["delayed_readiness"]["ready"])
        trajectory={}
        for level,phases in self.course.trajectory.items():
            trajectory[level]=[]
            for phase in phases:
                items=[result[oid] for oid in phase["outcomes"]]
                trajectory[level].append({"id":phase["id"],"title":phase["title"],"goal":phase["goal"],
                    "outcomes":len(items),"practice_complete":sum(x["practice"]["all_initial_complete"] for x in items),
                    "paired_positive_candidates":sum(x["diagnostic"]["paired_positive_candidate"] for x in items),
                    "runtime_blocked":sum(x["practice"]["runtime_blocked"]>0 for x in items)})
        return {"course_version":self.course.version,"at":stamp(now),"outcomes":result,"levels":bands,
                "trajectory":trajectory,
                "active_form":self.diagnostics.active_form(profile),
                "active_practice":[{"target":r["target"],"attempt_id":r["id"]} for r in active_practice],
                "active_diagnostic":[{"outcome":r["outcome"],"stage":r["stage"],"attempt_id":r["id"]} for r in active_diagnostic],
                "diagnostic_presentations":[r["presented_at"] for r in rows],
                "level_awarded":None,"mastery_status":"not_validated"}
    def next_action(self,profile,level,domain=None,*,started_at,max_reviews=12,max_new_targets=6,
                    max_diagnostics=2,placement=False,conversation_first=False,max_text_drills=None,phase=None):
        """Resume first, then due practice, due delayed checks, fresh checks or practice.

        Placement permits untrained initial diagnostic candidates but never skips
        content or changes a level. Caller must present through owning store.
        """
        if level not in LEVEL_ORDER or domain is not None and domain not in {o["domain"] for o in self.outcomes.values()}:
            raise ValueError("Unknown level/domain")
        if type(max_diagnostics) is not int or not 0<=max_diagnostics<=100 or type(placement) is not bool:
            raise ValueError("Invalid diagnostic budget or placement mode")
        phase_scope=self.practice.course.phase_outcomes(level,phase) if phase is not None else None
        now=utc(self.diagnostics.clock())
        start=utc(started_at)
        if start>now:
            raise ValueError("Session starts in future")
        if any(type(n) is not int or not 0<=n<=500 for n in (max_reviews,max_new_targets)):
            raise ValueError("Invalid practice session budgets")
        snap=self.snapshot(profile,at=now)
        used=sum(parse(t)>=start for t in snap["diagnostic_presentations"])
        meta={"diagnostic_presentations":used,"max_diagnostics":max_diagnostics,
              "mastery_status":"not_validated","level_awarded":None}
        if snap["active_form"]:
            if snap["active_practice"]:
                return {"action":"resolve_active_attempts","practice":snap["active_practice"],
                        "exam":snap["active_form"],**meta}
            return {"action":"resume_exam",**snap["active_form"],**meta}
        if snap["active_practice"] and snap["active_diagnostic"]:
            return {"action":"resolve_active_attempts","practice":snap["active_practice"],
                    "diagnostic":snap["active_diagnostic"],**meta}
        if snap["active_diagnostic"]:
            return {"action":"resume_diagnostic",**snap["active_diagnostic"][0],**meta}
        practice=self.practice.plan_session(profile,level,domain,started_at=start,
                                           max_reviews=max_reviews,max_new_targets=max_new_targets,
                                           conversation_first=conversation_first,max_text_drills=max_text_drills,phase=phase)
        if practice["action"] in ("resolve_phase_attempt","resume","review_due") or (
            practice["action"]=="practice" and practice.get("purpose") in ("retry_practice","delayed_practice")):
            return {**practice,"route":"practice",**meta}
        if used<max_diagnostics:
            scope=[x for x in snap["outcomes"].values() if LEVEL_ORDER.index(x["level"])<=LEVEL_ORDER.index(level)
                   and (domain is None or x["domain"]==domain)
                   and (phase_scope is None or x["outcome_id"] in phase_scope)]
            due=[x for x in scope if x["diagnostic"]["delayed_due"] and x["diagnostic"]["delayed_readiness"]["ready"]]
            if due:
                chosen=min(due,key=lambda x:x["diagnostic"]["delayed_due_at"])
                return {"action":"present_diagnostic","outcome":chosen["outcome_id"],"stage":"delayed",
                        "reason":"due_independent_retention_check",**meta}
            initial=[x for x in scope if x["level"]==level and x["diagnostic"]["initial"]=="not_attempted"
                     and x["diagnostic"]["initial_readiness"]["ready"] and
                     (placement or x["practice"]["all_initial_complete"] and not x["needs_attention"])]
            if initial:
                return {"action":"present_diagnostic","outcome":initial[0]["outcome_id"],"stage":"initial",
                        "reason":"placement_probe" if placement else "practice_completed_independent_check",**meta}
        return {**practice,"route":"practice",**meta}
