"""Explicit exercise queue, not a curriculum or lesson planner.

A caller chooses a level/domain for isolated practice and review. The guided
lesson planner never invokes this queue to introduce material. The old
count-based rotation and two-text-then-oral heuristic are removed.
"""
if __package__:
    from .learning import LEVEL_ORDER,check_profile,utc,iso
else:
    from learning import LEVEL_ORDER,check_profile,utc,iso

REVIEW_PURPOSES={"scheduled_review","delayed_practice","retry_practice"}
ORAL={"speech","say","hear","hear_say"}

def plan_practice(store,profile,level,domain=None,*,started_at,max_reviews=12,max_new_targets=6,
                  conversation_first=False,max_text_drills=None,phase=None,prefer_new=False):
    check_profile(profile)
    if level not in LEVEL_ORDER:
        raise ValueError("Unknown level")
    if any(type(n) is not int or not 0<=n<=500 for n in (max_reviews,max_new_targets)):
        raise ValueError("Invalid session budgets")
    if type(conversation_first) is not bool or type(prefer_new) is not bool or max_text_drills is not None and (type(max_text_drills) is not int or not 0<=max_text_drills<=500):
        raise ValueError("Invalid exercise preference")
    course=store.course
    scope=course.phase_outcomes(level,phase) if phase is not None else None
    now=store._now()
    start=utc(started_at)
    if start>now:
        raise ValueError("Session starts in the future")
    start_text=iso(start)
    with store._connection() as db:
        taught,attempts=store._history(db,profile)
    introduced=dict(taught)
    recent=[]
    active=None
    for target,rows in attempts.items():
        first=min(r["presented_at"] for r in rows)
        introduced[target]=min(introduced.get(target,first),first)
        for row in rows:
            if row["presented_at"]>=start_text:
                recent.append(row)
            if row["completed_at"] is None:
                active=row
    used_reviews=sum(r["purpose"] in REVIEW_PURPOSES for r in recent)
    used_new=sum(at>=start_text for at in introduced.values())
    oral_count=sum(course.public_task(r["target"],r["task"])["modality"] in ORAL for r in recent)
    text_count=len(recent)-oral_count
    meta={"session_started_at":start_text,"review_presentations":used_reviews,"new_targets_started":used_new,
          "max_reviews":max_reviews,"max_new_targets":max_new_targets,"text_presentations":text_count,
          "oral_presentations":oral_count,"max_text_drills":max_text_drills,
          "conversation_first":conversation_first,"phase_scope":phase,"mastery_status":"not_validated",
          "planning_mode":"exercise_queue"}
    if active:
        if scope is not None and course.targets[active["target"]]["outcome_id"] not in scope:
            return {"action":"resolve_phase_attempt","reason":"active_practice_outside_phase",
                    "attempt_id":active["id"],"target":active["target"],**meta}
        return {**store._action(active["target"],taught,attempts,now),**meta}
    current=LEVEL_ORDER.index(level)
    targets=[t for t in course.targets.values() if LEVEL_ORDER.index(t["level"])<=current
             and (domain is None or t["domain"]==domain) and (scope is None or t["outcome_id"] in scope)]
    if not any(t["level"]==level for t in targets):
        raise ValueError("Unknown or empty level/domain")
    # Explicit, stable curriculum order only as an exercise catalogue order.
    # No presentation-count rotation between unrelated outcomes.
    def order(t):
        p=course.phase_order[t["outcome_id"]]
        return (LEVEL_ORDER.index(t["level"]),p[1],p[2])
    targets.sort(key=order)
    due=[]
    work=[]
    waiting=[]
    blocked=0
    capped=0
    fresh_seen=set()
    fresh_available=False
    def oral(action):
        return (action.get("task") or course.targets[action["target"]]["tasks"][0])["modality"] in ORAL
    for t in targets:
        tid=t["id"]
        known=tid in introduced
        if not known and t["level"]!=level:
            continue
        if not known and t["teaching_required"]:
            if not store.target_ready(tid):
                blocked+=1
                continue
            if max_text_drills is not None and text_count>=max_text_drills and t["tasks"][0]["modality"] not in ORAL:
                capped+=1
                continue
            if used_new>=max_new_targets:
                fresh_available=True
                continue
            if t["outcome_id"] in fresh_seen:
                continue
        a=store._action(tid,taught,attempts,now)
        kind=a["action"]
        if kind in ("teach","practice","review_due") and max_text_drills is not None and text_count>=max_text_drills and not oral(a):
            capped+=1
            continue
        if kind=="review_due" or kind=="practice" and a.get("purpose") in REVIEW_PURPOSES:
            due.append(a)
        elif kind in ("teach","practice") and t["level"]==level:
            if known or used_new<max_new_targets:
                work.append(a)
                if not known:
                    fresh_seen.add(t["outcome_id"])
            else:
                fresh_available=True
        elif kind=="review_wait":
            waiting.append(a)
        elif kind=="blocked":
            blocked+=1
    due.sort(key=lambda a:a["due_at"])
    info={**meta,"review_backlog":len(due),"waiting":len(waiting),"blocked":blocked,
          "next_due_at":min((a["due_at"] for a in waiting),default=None),"pacing_blocked":capped}
    def select_work():
        if not work:
            return None
        # Work only in the earliest available phase for the requested level.
        first_phase=min(course.phase_order[a["outcome_id"]][1] for a in work)
        group=[a for a in work if course.phase_order[a["outcome_id"]][1]==first_phase]
        if conversation_first:
            oral_group=[a for a in group if oral(a)]
            if oral_group:
                group=oral_group
        # Finish an already introduced item before introducing another one.
        return min(group,key=lambda a:a["target"] not in introduced)
    chosen=select_work() if prefer_new else None
    if chosen is None and due and used_reviews<max_reviews:
        chosen=due[0]
    if chosen is None:
        chosen=select_work()
    if chosen is not None:
        return {**chosen,**info,"trajectory_phase":course.phase_order[chosen["outcome_id"]][0]}
    return {"action":"no_ready_task","reason":"session_budget_exhausted"
            if capped or fresh_available or (due and used_reviews>=max_reviews)
            else "no_eligible_target",**info}
