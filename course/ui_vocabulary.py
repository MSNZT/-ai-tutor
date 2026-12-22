"""FSRS self-review of observed lexical senses, separate from course grading."""
import csv
from datetime import datetime,timezone,timedelta
import hashlib
import io
import uuid
if __package__:
    from .ui_catalog import vocabulary_for_session,open_session
    from .ui_profiles import active_profile
    from .session_lock import session_lock
else:
    from ui_catalog import vocabulary_for_session,open_session
    from ui_profiles import active_profile
    from session_lock import session_lock

SCHEMA="""
CREATE TABLE IF NOT EXISTS ui_vocab_reviews(
 id INTEGER PRIMARY KEY,profile TEXT NOT NULL,sense TEXT NOT NULL,
 direction TEXT NOT NULL CHECK(direction IN ('recognition','production')),
 rating TEXT NOT NULL CHECK(rating IN ('again','hard','good','easy')),
 reviewed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ui_vocab_review_scope ON ui_vocab_reviews(profile,sense,direction,id);
CREATE TABLE IF NOT EXISTS ui_vocab_deferred(
 profile TEXT NOT NULL,sense TEXT NOT NULL,until_at TEXT NOT NULL,
 PRIMARY KEY(profile,sense)
);
CREATE TABLE IF NOT EXISTS ui_vocab_pending(
 profile TEXT PRIMARY KEY,token TEXT NOT NULL,sense TEXT NOT NULL,
 direction TEXT NOT NULL CHECK(direction IN ('recognition','production')),
 presented_at TEXT NOT NULL,revealed INTEGER NOT NULL CHECK(revealed IN (0,1))
);
"""
DIRECTIONS=("recognition","production")
RATINGS=("again","hard","good","easy")

def backend():
    try:from fsrs import Scheduler,Card,Rating
    except ImportError as exc:
        raise ValueError("Для повторения нужен FSRS: uv pip install --python <voice-root>/.venv/bin/python 'fsrs==6.3.0'") from exc
    return Scheduler(desired_retention=.9,enable_fuzzing=False),Card,Rating

def schedule(words,rows,now,engine):
    scheduler,Card,Rating=engine
    histories={}
    for row in rows:
        histories.setdefault((row["sense"],row["direction"]),[]).append(row)
    result=[]
    for word in words:
        if not word["translation"].strip():continue
        directions=("recognition",) if word.get("learning_target")=="receptive_first" else DIRECTIONS
        for direction in directions:
            key=(word["id"],direction)
            history=histories.get(key,[])
            created=min([datetime.fromisoformat(word["introduced_at"])]+[datetime.fromisoformat(r["reviewed_at"]) for r in history])
            card_id=int.from_bytes(hashlib.sha256(("|".join(key)).encode()).digest()[:7],"big")
            card=Card(card_id=card_id,due=created)
            for row in history:
                card,_=scheduler.review_card(card,getattr(Rating,row["rating"].capitalize()),
                                              review_datetime=datetime.fromisoformat(row["reviewed_at"]))
            result.append({"sense":key[0],"direction":key[1],"due":card.due,"reviews":len(history)})
    return sorted(result,key=lambda r:(r["due"]>now,r["reviews"]==0,r["due"],r["sense"],r["direction"]))

def export_tsv(words):
    output=io.StringIO()
    writer=csv.writer(output,delimiter="\t",lineterminator="\n")
    output.write("#separator:tab\n#html:false\n#columns:English\tRussian\n")
    for w in words:
        if w["translation"].strip():writer.writerow((w["expression"],w["translation"]))
    return output.getvalue()

def action(db,root,kind,*,expected,token=None,rating=None,clock=None,engine=None):
    if kind not in ("next","reveal","rate","skip","export"):
        raise ValueError("Unknown vocabulary action")
    if not isinstance(expected,str) or not expected:raise ValueError("Выбери профиль.")
    now=clock() if clock else datetime.now(timezone.utc)
    if now.tzinfo is None:raise ValueError("Timezone-aware time required")
    now=now.astimezone(timezone.utc)
    with session_lock(db):
        session=open_session(db,root)
        profile=active_profile(session,expected)
        if kind!="export":
            session.require_mobile_a0_check_closed(profile)
        words=vocabulary_for_session(session,profile)
        if kind=="export":return {"tsv":export_tsv(words),"count":len(words)}
        engine=engine or backend()
        store=session.practice
        with store._connection() as con:con.executescript(SCHEMA)
        by_id={w["id"]:w for w in words if w["translation"].strip()}
        with store._transaction() as con:
            pending=con.execute("SELECT * FROM ui_vocab_pending WHERE profile=?",(profile,)).fetchone()
            if pending and (pending["sense"] not in by_id or
                            (pending["direction"]=="production" and
                             by_id[pending["sense"]].get("learning_target")=="receptive_first")):
                con.execute("DELETE FROM ui_vocab_pending WHERE profile=?",(profile,))
                pending=None
            last_review=None
            if kind!="next":
                if not pending or pending["token"]!=token:
                    raise ValueError("Карточка изменилась. Открой следующую.")
                if kind=="reveal":
                    con.execute("UPDATE ui_vocab_pending SET revealed=1 WHERE profile=?",(profile,))
                elif kind=="skip":
                    con.execute("DELETE FROM ui_vocab_pending WHERE profile=?",(profile,))
                    # Postpone both directions of this exact sense, without
                    # modifying FSRS history or course evidence.
                    con.execute("INSERT OR REPLACE INTO ui_vocab_deferred VALUES (?,?,?)",
                                (profile,pending["sense"],(now+timedelta(minutes=10)).isoformat()))
                elif kind=="rate":
                    if rating not in RATINGS:
                        raise ValueError("Выбери оценку повторения.")
                    # Again/Good are explicit, voluntary self-ratings; reveal
                    # remains available but is not an obligatory extra click.
                    if rating in ("hard","easy") and not pending["revealed"]:
                        raise ValueError("Сначала покажи ответ.")
                    w=by_id[pending["sense"]]
                    if rating=="again":
                        last_review={"expression":w["expression"],"translation":w["translation"]}
                    con.execute("INSERT INTO ui_vocab_reviews(profile,sense,direction,rating,reviewed_at) VALUES (?,?,?,?,?)",
                                (profile,pending["sense"],pending["direction"],rating,now.isoformat()))
                    con.execute("DELETE FROM ui_vocab_pending WHERE profile=?",(profile,))
                    # Do not immediately turn the same word around. This
                    # short queue cooldown is separate from the FSRS due date.
                    con.execute("INSERT OR REPLACE INTO ui_vocab_deferred VALUES (?,?,?)",
                                (profile,pending["sense"],(now+timedelta(minutes=1)).isoformat()))
            rows=[dict(r) for r in con.execute("SELECT * FROM ui_vocab_reviews WHERE profile=? ORDER BY reviewed_at,id",(profile,))]
            cards=schedule(words,rows,now,engine)
            con.execute("DELETE FROM ui_vocab_deferred WHERE profile=? AND until_at<=?",(profile,now.isoformat()))
            deferred={r["sense"]:datetime.fromisoformat(r["until_at"]) for r in con.execute(
                "SELECT sense,until_at FROM ui_vocab_deferred WHERE profile=?",(profile,))}
            for r in cards:
                r["available_at"]=max(r["due"],deferred.get(r["sense"],r["due"]))
            due=[r for r in cards if r["available_at"]<=now]
            pending=con.execute("SELECT * FROM ui_vocab_pending WHERE profile=?",(profile,)).fetchone()
            if not pending and due:
                chosen=due[0]
                con.execute("INSERT INTO ui_vocab_pending VALUES (?,?,?,?,?,0)",
                            (profile,uuid.uuid4().hex,chosen["sense"],chosen["direction"],now.isoformat()))
                pending=con.execute("SELECT * FROM ui_vocab_pending WHERE profile=?",(profile,)).fetchone()
            result={"due":len(due),"total_cards":len(cards),"next_due_at":min((r["available_at"].isoformat() for r in cards if r["available_at"]>now),default=None),
                    "card":None,"message":"Нет карточек к повторению.",
                    "last_review":last_review}
            if kind=="skip" and not pending:result["message"]="Слово отложено на 10 минут. Других карточек сейчас нет."
            if pending:
                w=by_id[pending["sense"]]
                prompt,answer=(w["expression"],w["translation"]) if pending["direction"]=="recognition" else (w["translation"],w["expression"])
                result.update(card={"id":pending["token"],"direction":pending["direction"],"prompt":prompt,
                                    "answer":answer if pending["revealed"] else None,"revealed":bool(pending["revealed"])},
                              message="Вспомни значение." if pending["direction"]=="recognition" else "Вспомни английское выражение.")
            return result
