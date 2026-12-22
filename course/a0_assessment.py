"""A0 independent evidence report, separate from guided lesson completion.

No prompts, transcripts, score averaging, new exposures, or level award.
Availability is the ledger's contract, not proof of an integrated UI or
an authenticated/validated reviewer. The next check is advice only.
"""
from datetime import datetime

if __package__:
    from .grammar_diagnostics import MIN_DELAY,profile_ok,stamp,utc
    from .learner_model import independent_candidate,observation_state
else:
    from grammar_diagnostics import MIN_DELAY,profile_ok,stamp,utc
    from learner_model import independent_candidate,observation_state

AREAS=(
    ("listening","Понимание на слух"),
    ("reading","Чтение"),
    ("spoken_production","Устные ответы и вопросы"),
    ("interaction","Диалог и переспрос"),
    ("writing","Письмо"),
    ("grammar","Грамматика"),
    ("lexis","Лексика"),
    ("phonology","Звуки, произношение и ударение"),
    ("pragmatics","Уместность и передача информации"),
    ("integration","Применение в новой ситуации"),
)
STAGES=("initial","delayed")
MOBILE_MODALITIES=frozenset(("text","hear","hear_action"))

def area(outcome):
    if outcome["domain"]=="speaking":
        return {"en.a0.speaking.01":"spoken_production",
                "en.a0.speaking.02":"interaction"}[outcome["group_id"]]
    return outcome["domain"]

def phase_complete(progress):
    return bool(progress and progress["total_steps"]>0
                and progress["completed_steps"]==progress["total_steps"]
                and not progress["deferred_steps"]
                and not progress["pending_tutor_reply"])

def _stage(diagnostics,oid,stage,row,*,phase_ready,first,due,now):
    contract=diagnostics.readiness(oid,stage)
    state=observation_state(row)
    if row and row["form_status"]=="active" and row["completed_at"] is not None:
        state="withheld"
    if row is not None:
        availability="in_progress" if row["completed_at"] is None else "closed"
    elif stage=="delayed" and due is None:
        availability="needs_fresh_initial" if first and first["completed_at"] and first["form_status"]!="active" else "requires_initial"
    elif not contract["ready"]:
        availability="runtime_blocked"
    elif not phase_ready:
        availability="after_phase"
    elif stage=="delayed" and now<due:
        availability="not_due"
    else:
        availability="ready"
    positive=independent_candidate(row)
    # A spent, non-positive observation cannot be converted into a fresh
    # diagnostic by replaying the same item. Active forms withhold results.
    fresh_required=bool(row and row["completed_at"] and state!="withheld" and not positive)
    return {"state":state,"availability":availability,"modality":contract["modality"],
            "missing":contract["missing"],"independent_candidate":positive,
            "dimensions":row["dimension_ratings"] if row and state not in ("withheld","in_progress","ungraded") else None,
            "fresh_check_required":fresh_required,
            "technical_failure":bool(row and row["technical_failure"] and state!="withheld")}

def _counts(rows):
    return {"outcomes":len(rows),
            "initial_candidates":sum(r["initial"]["independent_candidate"] for r in rows),
            "paired_candidates":sum(r["paired_candidate"] for r in rows),
            "language_gaps":sum(r["language_gap"] for r in rows),
            "fresh_checks_required":sum(r["fresh_check_required"] for r in rows),
            "runtime_blocked":sum(r["runtime_blocked"] for r in rows)}

def report(diagnostics,profile,phases,phase_progress,*,active_practice=False):
    """Use actual A0 outcome IDs and the completed, contiguous guided prefix.

    Phase completion permits an initial check, even though guided teaching is
    not the separate bank's practice-completion flag. Independent evidence
    already recorded (e.g. placement) is displayed regardless of this policy.
    """
    profile_ok(profile)
    now=utc(diagnostics.clock())
    outcomes={o["id"]:o for o in diagnostics.diagnostic.package.outcomes() if o["level"]=="A0"}
    by_phase={}
    phase_rows=[]
    prefix=True
    for phase in phases:
        pid=phase["id"]
        for oid in phase["outcomes"]:
            if oid not in outcomes or oid in by_phase:
                raise ValueError("Invalid A0 assessment phase mapping")
            by_phase[oid]=pid
        complete=prefix and phase_complete(phase_progress.get(pid))
        phase_rows.append({"id":pid,"title":phase["title"],"complete":complete})
        prefix=complete
    if not phases or set(by_phase)!=set(outcomes):
        raise ValueError("Incomplete A0 assessment phase mapping")
    ready_phases={p["id"] for p in phase_rows if p["complete"]}
    observed=diagnostics.observation_snapshot(profile)
    rows_by_outcome={}
    for row in observed:
        if row["outcome"] in outcomes:
            rows_by_outcome.setdefault(row["outcome"],{})[row["stage"]]=row
    result=[]
    initial_checks=[]
    delayed_checks=[]
    # Stable trajectory order instead of alphabetical outcome/section order.
    for oid,pid in by_phase.items():
        outcome=outcomes[oid]
        rows=rows_by_outcome.get(oid,{})
        first=rows.get("initial")
        due=None
        if first and first["completed_at"] and first["response_present"] and first["form_status"] in (None,"complete"):
            due=datetime.fromisoformat(first["completed_at"])+MIN_DELAY
        stages={stage:_stage(diagnostics,oid,stage,rows.get(stage),
                            phase_ready=pid in ready_phases,first=first,due=due,now=now)
                for stage in STAGES}
        second=rows.get("delayed")
        paired=bool(all(stages[stage]["independent_candidate"] for stage in STAGES)
                    and first and second and first["id"]!=second["id"]
                    and first["task"]!=second["task"] and due is not None
                    and datetime.fromisoformat(second["presented_at"])>=due)
        item={"outcome_id":oid,"goal":outcome["statement"],"area":area(outcome),"phase_id":pid,
              **stages,"paired_candidate":paired,
              "language_gap":any(stages[stage]["state"] in ("partial","not_demonstrated") for stage in STAGES),
              "fresh_check_required":any(stages[stage]["fresh_check_required"] for stage in STAGES),
              # Previously collected evidence is not invalidated when an
              # adapter is offline. Count outstanding, unpresented checks.
              "runtime_blocked":any((rows.get(stage) is None or rows[stage]["completed_at"] is None)
                                    and stages[stage]["missing"] for stage in STAGES),
              "delayed_due_at":stamp(due) if due else None}
        result.append(item)
        for stage,queue in (("initial",initial_checks),("delayed",delayed_checks)):
            if stages[stage]["availability"]=="ready":
                queue.append({"outcome_id":oid,"goal":item["goal"],"area":item["area"],
                              "phase_id":pid,"stage":stage,"due_at":item["delayed_due_at"] if stage=="delayed" else None})
    active_form=diagnostics.active_form(profile)
    pending=[r for r in observed if r["completed_at"] is None]
    active=bool(active_practice or active_form or pending)
    delayed_checks.sort(key=lambda r:r["due_at"])
    ready_routes=delayed_checks+initial_checks
    next_check=ready_routes[0] if ready_routes and not active else None
    # The mobile executor is deliberately narrower than the ledger: a
    # declared recording/review capability does not mean a mobile speech
    # examiner exists. Never route a speech diagnostic to a text field.
    mobile={"status":"unavailable"}
    if active:
        mobile={"status":"blocked"}
        if not active_practice and not active_form and len(pending)==1:
            row=pending[0]
            oid=row["outcome"]
            if oid in outcomes and row["form_attempt_id"] is None:
                contract=diagnostics.readiness(oid,row["stage"])
                if contract["modality"] in MOBILE_MODALITIES:
                    # Even if the audio adapter disappeared, the learner
                    # must be able to explicitly close an exposed item.
                    mobile={"status":"resume","outcome_id":oid,"stage":row["stage"],
                            "area":area(outcomes[oid]),"modality":contract["modality"],
                            "attempt_id":row["id"]}
    else:
        for route in ready_routes:
            contract=diagnostics.readiness(route["outcome_id"],route["stage"])
            if contract["modality"] in MOBILE_MODALITIES:
                mobile={"status":"ready","outcome_id":route["outcome_id"],
                        "stage":route["stage"],"area":route["area"],"modality":contract["modality"]}
                break
    counts=_counts(result)
    if any(r["area"] not in dict(AREAS) for r in result):
        raise ValueError("Unclassified A0 assessment outcome")
    route_complete=all(p["complete"] for p in phase_rows)
    status=("route_in_progress" if not route_complete else
            "paired_candidates_for_review" if counts["paired_candidates"]==counts["outcomes"] else
            "independent_evidence_pending")
    unmet=[]
    if not route_complete:
        unmet.append("guided_route")
    if counts["paired_candidates"]!=counts["outcomes"]:
        unmet.append("independent_pairs")
    if active:
        unmet.append("active_attempt")
    exit_gate={"ready_for_final_review":not unmet,"unmet":unmet,
               "required_pairs":counts["outcomes"],"confirmed_candidate_pairs":counts["paired_candidates"],
               "minimum_delay_days":MIN_DELAY.days,"qualified_review_required":True,
               "promotion_automatic":False}
    return {"scope":"a0_provisional_assessment","course_version":diagnostics.diagnostic.version,
            "status":status,"route_complete":route_complete,"phases":phase_rows,
            "totals":counts,
            "areas":[{"id":key,"title":title,**_counts([r for r in result if r["area"]==key])}
                     for key,title in AREAS],
            "outcomes":result,
            "next_check":next_check,"ready_checks":len(ready_routes) if not active else 0,
            "mobile_executor":mobile,"exit_gate":exit_gate,
            "blocked_by_active_attempt":active,
            "review_outcomes":[r["outcome_id"] for r in result if r["language_gap"]],
            "fresh_checks_required":[r["outcome_id"] for r in result if r["fresh_check_required"]],
            "mastery_status":"not_validated","level_awarded":None,
            "calibration_status":"not_calibrated","promotion_automatic":False}

def public_summary(assessment):
    """Do not put the next exact goal, task, rubric, or ratings on the UI."""
    suggestion=assessment["next_check"]
    mobile=assessment["mobile_executor"]
    public_mobile={"status":mobile["status"]}
    if mobile["status"] in ("ready","resume"):
        public_mobile.update(stage=mobile["stage"],area_title=dict(AREAS)[mobile["area"]],modality=mobile["modality"])
    return {**{k:assessment[k] for k in ("scope","status","route_complete","totals","areas",
                                       "ready_checks","blocked_by_active_attempt","mastery_status","level_awarded")},
            "mobile_executor":public_mobile,"exit_gate":assessment["exit_gate"],
            "next_check":{"stage":suggestion["stage"],"area_title":dict(AREAS)[suggestion["area"]]}
                         if suggestion else None}
