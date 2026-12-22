"""Optional written retrieval from exposed senses, using lesson recall history."""
from datetime import datetime,timezone
import uuid
if __package__:
    from .ui_catalog import vocabulary_for_session,open_session
    from .ui_profiles import active_profile
    from .session_lock import session_lock
    from .guided_lexical_catchup import SCHEMA
    from .guided_contextual_recall import (a0_model_recall_exclusions,binding_hash,
        due_schedule,recall_history,recall_result,retire_pending,_keys,_validate)
else:
    from ui_catalog import vocabulary_for_session,open_session
    from ui_profiles import active_profile
    from session_lock import session_lock
    from guided_lexical_catchup import SCHEMA
    from guided_contextual_recall import (a0_model_recall_exclusions,binding_hash,
        due_schedule,recall_history,recall_result,retire_pending,_keys,_validate)

def eligible_words(course,words,keys):
    exclusions=a0_model_recall_exclusions(course)
    result={}
    for word in words:
        sid=word["id"]
        task=course.review_tasks.get(sid)
        if (not task or task["phase"]!="production" or task["id"] not in keys
                or word.get("learning_target")=="receptive_first"
                or (course.targets[sid]["level"]=="A0" and sid in exclusions)):
            continue
        result[sid]=word
    return result

def _pending(con,profile):
    return con.execute("SELECT * FROM guided_contextual_recall WHERE profile=? "
                       "AND opening LIKE 'manual/%' AND completed_at IS NULL "
                       "ORDER BY presented_at DESC,rowid DESC LIMIT 1",(profile,)).fetchone()

def _public(course,keys,row):
    task,_=_validate(course,keys,row)
    return {"id":row["opening"],"prompt":task["prompt"],
            "level":course.targets[row["sense_id"]]["level"]}

def action(db,root,kind,*,expected,token=None,answer=None,clock=None):
    if kind not in ("next","answer","skip"):
        raise ValueError("Unknown contextual recall action")
    if not isinstance(expected,str) or not expected:
        raise ValueError("Выбери профиль.")
    if (kind=="next" and (token is not None or answer is not None)
            or kind!="next" and (not isinstance(token,str) or not token.startswith("manual/"))
            or kind=="skip" and answer is not None):
        raise ValueError("Invalid contextual recall request")
    now=clock() if clock else datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("Timezone-aware time required")
    now=now.astimezone(timezone.utc)
    with session_lock(db):
        session=open_session(db,root)
        profile=active_profile(session,expected)
        session.require_mobile_a0_check_closed(profile)
        store=session.practice
        course=store.course
        keys=_keys(course)
        words=eligible_words(course,vocabulary_for_session(session,profile,contextual_only=True),keys)
        exposure={sid:w["introduced_at"] for sid,w in words.items()}
        with store._connection() as con:
            con.executescript(SCHEMA)
        with store._transaction() as con:
            recall_history(con,course,keys,profile)
            pending=_pending(con,profile)
            feedback=None
            if pending and (pending["sense_id"] not in words
                            or datetime.fromisoformat(exposure[pending["sense_id"]])>
                               datetime.fromisoformat(pending["presented_at"])):
                # Progress may have changed since the user left this page.
                # An obsolete question gives no learning evidence.
                con.execute("UPDATE guided_contextual_recall SET completed_at=presented_at,result='skipped' "
                            "WHERE profile=? AND route_id=? AND opening=?",
                            (profile,pending["route_id"],pending["opening"]))
                pending=None
            if kind!="next":
                if not pending or pending["opening"]!=token:
                    raise ValueError("Задание изменилось. Обнови очередь повторений.")
                if now<datetime.fromisoformat(pending["presented_at"]):
                    raise ValueError("Проверь время на Mac.")
                _,key=_validate(course,keys,pending)
                feedback=recall_result(key["reference"],answer,kind=="skip")
                if feedback["status"]!="invalid_input":
                    con.execute("UPDATE guided_contextual_recall SET completed_at=?,result=? "
                                "WHERE profile=? AND route_id=? AND opening=?",
                                (now.isoformat(),feedback["status"],profile,pending["route_id"],token))
                    pending=None
            history=recall_history(con,course,keys,profile)
            dates=due_schedule(exposure,history)
            due=[sid for stamp,sid in dates if stamp<=now]
            if kind=="next" and pending is None and due:
                sid=due[0]
                task=course.review_tasks[sid]
                key=keys[task["id"]]
                retire_pending(con,profile,sid)
                con.execute("INSERT INTO guided_contextual_recall VALUES (?,?,?,?,?,?,?,NULL,NULL)",
                            (profile,words[sid]["route_id"],"manual/"+uuid.uuid4().hex,sid,
                             task["id"],binding_hash(task,key),now.isoformat()))
                pending=_pending(con,profile)
            # A reserved card remains visible even during its one-day
            # interruption cooldown. Count it once, not as a second review.
            active=pending["sense_id"] if pending else None
            due_count=len(set(due)|({active} if active else set()))
            next_due=min((stamp for stamp,sid in dates if stamp>now and sid!=active),default=None)
            message=("Впиши английское слово или выражение вместо пропуска." if pending else
                     "Есть задания к повторению." if due_count else
                     "Пока нет заданий к повторению." if words else
                     "Здесь появятся контексты уже изученных выражений.")
            if feedback and feedback["status"]=="invalid_input":
                message="Введи английское выражение вместо пропуска или пропусти задание."
            return {"due":due_count,"total":len(words),
                    "next_due_at":next_due.isoformat() if next_due else None,
                    "card":_public(course,keys,pending) if pending else None,
                    "feedback":feedback,"message":message}
