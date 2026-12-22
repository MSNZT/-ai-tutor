"""Formative follow-up to completed independent A0 observations.

Only the authored teaching route is consulted. No diagnostic task/rubric,
recorded answer, future reserve, or independent credit enters this projection.
"""
if __package__:
    from .a0_assessment import AREAS, PRACTICE_ONLY
    from .lesson_planner import LessonPlan
else:
    from a0_assessment import AREAS, PRACTICE_ONLY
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
        if row["phase_id"] not in complete:
            result["awaiting_instruction"] += 1
        else:
            ready.setdefault(row["phase_id"], {})[row["outcome_id"]] = row["area"]

    titles = dict(AREAS)
    titles["phonology"] = "Различение звуков на слух"
    for phase in course.trajectory["A0"]:
        pid = phase["id"]
        candidates = ready.get(pid)
        if not candidates:
            continue
        plan = plans[pid] if plans is not None else LessonPlan(course, "A0", pid)
        covered = set()
        for lesson in plan.lessons:
            kinds = {step["kind"] for step in lesson["steps"]}
            matched = {oid for oid in lesson["outcomes"] if oid in candidates
                       and kinds & ACTIVITIES[candidates[oid]]}
            if not matched:
                continue
            covered.update(matched)
            areas = {candidates[oid] for oid in matched}
            result["lessons"].append({
                "phase_id": pid, "lesson_id": lesson["id"], "title": lesson["title"],
                "areas": [titles[key] for key, _ in AREAS if key in areas],
            })
        result["unmapped"] += len(set(candidates) - covered)
    result["status"] = ("ready" if result["lessons"] else
                        "unmapped" if result["unmapped"] else "after_instruction")
    return result
