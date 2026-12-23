"""Formative follow-up to completed independent A0 observations.

Only the authored teaching route is consulted. No diagnostic task/rubric,
recorded answer, future reserve, or independent credit enters this projection.
"""
if __package__:
    from .a0_assessment import AREAS, PRACTICE_ONLY, CHECK_READY_PHASE
    from .lesson_planner import LessonPlan
else:
    from a0_assessment import AREAS, PRACTICE_ONLY, CHECK_READY_PHASE
    from lesson_planner import LessonPlan

# A lesson must explicitly declare the outcome AND contain an activity in its
# skill family. A listening goal, for example, cannot map to just a model
# played aloud; the learner must actually interpret an auditory stimulus.
ACTIVITIES = {
    "listening": frozenset(("listen_choice", "dictation")),
    "reading": frozenset(("read_choice", "write")),
    "writing": frozenset(("write",)),
    "phonology": frozenset(("listen_choice",)),
    "spoken_production": frozenset(("recall", "respond", "personal", "conversation")),
    "interaction": frozenset(("recall", "respond", "personal", "conversation")),
    "grammar": frozenset(("recall", "respond", "personal", "read_choice", "write", "conversation")),
    "lexis": frozenset(("recall", "respond", "personal", "number", "listen_choice", "read_choice", "dictation", "write", "conversation")),
    "pragmatics": frozenset(("recall", "respond", "personal", "conversation", "write")),
    "integration": frozenset(("conversation", "dictation", "write", "recall", "respond")),
}


# The simple reactions goal has a second authored context: accepting a
# request with Sure/Okay in phase 3. Its phase-1 Yes/No lesson alone is
# insufficient; pin this cross-phase teaching link without changing IDs.
EXTRA_LESSONS={"en.a0.lexis.03.o03":("a0.phase.03","needs_requests")}


def recommendations(course, assessment, *, plans=None):
    """Public lesson references for genuine gaps, not for ungraded attempts.

    Return options only from completed phases of the contiguous guided
    route. A gap observed during placement is not permission to jump ahead.
    Counts describe outcomes, not specific erroneous words or sound targets.
    """
    gaps = [r for r in assessment["outcomes"]
            if r["language_gap"] and r["outcome_id"] not in PRACTICE_ONLY]
    result = {"status": "no_gaps", "gap_count": len(gaps),
              "awaiting_instruction": 0, "unmapped": 0, "lessons": []}
    if assessment["blocked_by_active_attempt"]:
        result["status"] = "blocked"
        return result
    if not gaps:
        return result

    complete = {p["id"] for p in assessment["phases"] if p["complete"]}
    ready = {}
    for row in gaps:
        oid=row["outcome_id"]
        if CHECK_READY_PHASE.get(oid,row["phase_id"]) not in complete:
            result["awaiting_instruction"] += 1
        else:
            ready.setdefault(row["phase_id"], {})[oid] = row["area"]
            if oid in EXTRA_LESSONS:
                pid,_=EXTRA_LESSONS[oid]
                ready.setdefault(pid,{})[oid]=row["area"]

    titles = dict(AREAS)
    titles["phonology"] = "Различение звуков на слух"
    covered=set()
    expected=set().union(*(set(c) for c in ready.values())) if ready else set()
    for phase in course.trajectory["A0"]:
        pid = phase["id"]
        candidates = ready.get(pid)
        if not candidates:
            continue
        plan = plans[pid] if plans is not None else LessonPlan(course, "A0", pid)
        for lesson in plan.lessons:
            kinds = {step["kind"] for step in lesson["steps"]}
            matched = {oid for oid in candidates
                       if (oid in lesson["outcomes"] or EXTRA_LESSONS.get(oid)==(pid,lesson["id"]))
                       and kinds & ACTIVITIES[candidates[oid]]}
            if not matched:
                continue
            covered.update(matched)
            areas = {candidates[oid] for oid in matched}
            result["lessons"].append({
                "phase_id": pid, "lesson_id": lesson["id"], "title": lesson["title"],
                "areas": [titles[key] for key, _ in AREAS if key in areas],
            })
    result["unmapped"] = len(expected-covered)
    result["status"] = ("ready" if result["lessons"] else
                        "unmapped" if result["unmapped"] else "after_instruction")
    return result
