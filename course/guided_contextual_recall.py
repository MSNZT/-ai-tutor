"""Bounded delayed lexical retrieval in an authored context, without LLM scoring.

Only exposed productive senses qualify. The Russian cue makes this controlled
retrieval, not free production or proficiency evidence. Other valid expressions
are not declared wrong. Do not feed these outcomes into FSRS self-ratings.
"""
import hashlib
import json
import re
from datetime import datetime,timedelta
if __package__:
    from .guided_lexical_catchup import LEVELS,SCHEMA
    from .guided_lexical_packs import SCHEMA as PACK_SCHEMA,load_all_packs,fingerprint
    from .guided_alignment import load_alignment,exposure_snapshot
    from .guided_vocabulary import load_vocabulary,vocabulary_snapshot
    from .lesson_planner import normalize
    from .learning import REVIEW_DAYS
else:
    from guided_lexical_catchup import LEVELS,SCHEMA
    from guided_lexical_packs import SCHEMA as PACK_SCHEMA,load_all_packs,fingerprint
    from guided_alignment import load_alignment,exposure_snapshot
    from guided_vocabulary import load_vocabulary,vocabulary_snapshot
    from lesson_planner import normalize
    from learning import REVIEW_DAYS

def binding_hash(task,key):
    return hashlib.sha256(json.dumps([task,key],sort_keys=True,ensure_ascii=False,
                                    separators=(",",":")).encode()).hexdigest()

def select_due(exposure,history,now):
    """Oldest due first; skip/interruption postpones, but is not a failure."""
    candidates=[]
    for sid,stamp in exposure.items():
        rows=history.get(sid,[])
        streak=0
        for row in reversed(rows):
            if row["result"] in (None,"skipped"):
                continue
            if row["result"]!="recalled":
                break
            streak+=1
        delay=REVIEW_DAYS[min(streak,len(REVIEW_DAYS)-1)]
        last=datetime.fromisoformat(stamp)
        if rows:
            latest=rows[-1]
            last=max(last,datetime.fromisoformat(latest["completed_at"] or latest["presented_at"]))
            if latest["result"] in (None,"skipped","not_confirmed"):
                delay=REVIEW_DAYS[0]
        due=last+timedelta(days=delay)
        if due<=now:
            candidates.append((due,sid))
    return min(candidates)[1] if candidates else None

def a0_model_recall_exclusions(course):
    """Preserve direct bank scheduling and the authored reception-only core."""
    entries=json.loads((course.package.root/"authoring"/"lessons"/"a0_core_lexicon.json").read_bytes())["entries"]
    receptive={row["lexical_target"] for row in entries
               if row["category"]=="receptive" and row["lexical_target"]}
    direct={card.target for card in course.guided_skills.reviews.values()
            if not card.options}
    return receptive|direct


def _keys(course):
    return {k["task_id"]:k for k in course.review_keys}

def _validate(course,keys,row):
    task=course.review_tasks.get(row["sense_id"])
    key=keys.get(row["task_id"])
    if (task is None or key is None or task["id"]!=row["task_id"]
            or task["phase"]!="production" or row["binding_hash"]!=binding_hash(task,key)):
        raise ValueError("Contextual recall contract changed; explicit migration required")
    return task,key

def _superseded(db,row):
    retired=db.execute("SELECT 1 FROM superseded_lexical_recall WHERE task_id=? AND binding_hash=?",
                       (row["task_id"],row["binding_hash"])).fetchone()
    if retired and row["completed_at"] is None:
        raise ValueError("An active recall cannot use a superseded lexical prompt")
    return bool(retired)

class ContextualRecall:
    def __init__(self,queue):
        self.queue=queue
        self.planner=queue.planner
        self.store=queue.store
        self.course=self.store.course
        self.keys=_keys(self.course)
        self.alignment=None
        self.vocabulary=None
        self.a0_model_exclusions=None
        if self.planner.plan.level in LEVELS:
            with self.store._connection() as db:
                db.executescript(SCHEMA+PACK_SCHEMA)

    def _load(self):
        if self.queue.packs is None:
            self.queue.packs=load_all_packs(self.course,level=self.planner.plan.level)
        if self.alignment is None:
            self.alignment=load_alignment(self.course)
            self.vocabulary=load_vocabulary(self.course,level=self.planner.plan.level)
            if self.planner.plan.level=="A0":
                self.a0_model_exclusions=a0_model_recall_exclusions(self.course)

    def _exposures(self,db):
        """Same-level completed prefix plus current observed steps/acks."""
        result={}
        def add(sid,stamp):
            task=self.course.review_tasks.get(sid)
            if task and task["phase"]=="production" and self.course.targets[sid]["level"]==self.planner.plan.level:
                if sid not in result or datetime.fromisoformat(stamp)>datetime.fromisoformat(result[sid]):
                    result[sid]=stamp
        plan=self.planner.plan
        while plan is not None and plan.level==self.planner.plan.level:
            done=self.planner._completed_for(db,plan)
            observations=self.planner._observations(db,done,plan)
            # Direct A0 production cards retain their own schedule.
            # Other observed models may use the same bounded contextual slot.
            for row in (exposure_snapshot(plan,observations,self.alignment)+
                        vocabulary_snapshot(plan,observations,self.vocabulary)):
                if plan.level=="A0" and row["target"] in self.a0_model_exclusions:
                    continue
                add(row["target"],row["last_exposure_at"])
            packs={p["id"]:p for p in self.queue.packs.get(plan.route_id,{}).values()}
            for row in db.execute("SELECT * FROM guided_lexical_pack_results "
                                  "WHERE profile=? AND route_id=? AND result='acknowledged'",
                                  (self.planner.profile,plan.route_id)):
                pack=packs.get(row["pack_id"])
                if pack is None or row["fingerprint"]!=fingerprint(plan,pack):
                    raise ValueError("Lexical pack changed; explicit migration required")
                for item in pack["items"]:
                    add(item["target"],row["resolved_at"])
            plan=plan.previous
        return result

    def _current(self,db,opening):
        row=db.execute("SELECT * FROM guided_contextual_recall WHERE profile=? AND route_id=? AND opening=?",
                       (self.planner.profile,self.planner.plan.route_id,opening)).fetchone()
        if row and not _superseded(db,row):
            _validate(self.course,self.keys,row)
        return row

    def _public(self,row):
        task,_=_validate(self.course,self.keys,row)
        return {"opening":row["opening"],"task":task["id"],"prompt":task["prompt"]}

    def offer(self,lesson):
        if (self.planner.plan.level not in LEVELS
                or "written_response" not in getattr(self.store,"capabilities",())):
            return None
        with self.store._connection() as db:
            db.execute("BEGIN")
            opening=self.queue._opening(db,lesson)
            if opening is None:
                return None
            row=self._current(db,opening)
            if row:
                return self._public(row) if row["completed_at"] is None else None
            if self.queue._reserved(db,opening,kind="recall"):
                return None
        self._load()
        with self.store._transaction() as db:
            if self.queue._opening(db,lesson)!=opening:
                return None
            row=self._current(db,opening)
            if row:
                return self._public(row) if row["completed_at"] is None else None
            if self.queue._reserved(db,opening,kind="recall"):
                return None
            history={}
            for row in db.execute("SELECT * FROM guided_contextual_recall "
                                  "WHERE profile=? ORDER BY presented_at,rowid",(self.planner.profile,)):
                if _superseded(db,row):
                    continue
                _validate(self.course,self.keys,row)
                history.setdefault(row["sense_id"],[]).append(row)
            now=self.store._now()
            sid=select_due(self._exposures(db),history,now)
            if sid is None:
                return None
            task=self.course.review_tasks[sid]
            key=self.keys[task["id"]]
            db.execute("INSERT INTO guided_contextual_recall VALUES (?,?,?,?,?,?,?,NULL,NULL)",
                       (self.planner.profile,self.planner.plan.route_id,opening,sid,
                        task["id"],binding_hash(task,key),now.isoformat()))
            return self._public(self._current(db,opening))

    def resolve(self,lesson,task_id,*,answer=None,skip=False):
        if (type(skip) is not bool or (skip and answer is not None)
                or (not skip and (not isinstance(answer,str) or not answer.strip()
                    or len(answer)>300 or not re.search(r"[A-Za-z0-9]",answer)))):
            return {"status":"invalid_input"}
        with self.store._transaction() as db:
            opening=self.queue._opening(db,lesson)
            if opening is None:
                return {"status":"stale"}
            row=self._current(db,opening)
            if row is None or row["task_id"]!=task_id or row["completed_at"] is not None:
                return {"status":"stale"}
            _,key=_validate(self.course,self.keys,row)
            reference=key["reference"]
            if not skip and normalize(answer)!=normalize(reference):
                # A question/help request is not evidence that the learner
                # failed to recall a word. Check an exact target first: some
                # A0 expressions are themselves repair questions.
                if __package__:
                    from .desktop_lesson import speech_intent
                else:
                    from desktop_lesson import speech_intent
                if re.search(r"[А-Яа-яЁё]",answer) or speech_intent(answer) in ("help","skip","replay"):
                    return {"status":"invalid_input"}
            now=self.store._now()
            if now<datetime.fromisoformat(row["presented_at"]):
                return {"status":"unavailable"}
            status=("skipped" if skip else
                    "recalled" if normalize(answer)==normalize(reference) else "not_confirmed")
            db.execute("UPDATE guided_contextual_recall SET completed_at=?,result=? "
                       "WHERE profile=? AND route_id=? AND opening=?",
                       (now.isoformat(),status,self.planner.profile,self.planner.plan.route_id,opening))
            result={"status":status}
            if not skip:
                result["reference"]=reference
            return result

def recall_snapshot(store,profile):
    """Only results/timestamps, no private answers or learner text."""
    keys=_keys(store.course)
    with store._connection() as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='guided_contextual_recall'").fetchone():
            return []
        rows=[]
        for row in db.execute("SELECT * FROM guided_contextual_recall WHERE profile=? "
                              "ORDER BY presented_at,rowid",(profile,)):
            superseded=_superseded(db,row)
            if not superseded:
                _validate(store.course,keys,row)
            data={k:row[k] for k in ("route_id","opening","sense_id","task_id","presented_at","completed_at","result")}
            data.update(controlled_retrieval=True,independent_mastery=False)
            if superseded:
                data.update(superseded=True,controlled_retrieval=False)
            rows.append(data)
        return rows
