"""Offline draft text-practice scheduler and persistent learner history.

No LLM, app imports, mastery promotion or speech-to-text substitution.
The grading caller is trusted; a rating is a provisional practice observation.
"""
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path
from copy import deepcopy
import hashlib
import json
import sqlite3
import uuid
if __package__:
    from .reader import CoursePackage
    from .validate import read,load
    from .lexical_review import load_review_banks
    from .trajectory import load_trajectory
else:
    from reader import CoursePackage
    from validate import read,load
    from lexical_review import load_review_banks
    from trajectory import load_trajectory

REVIEW_DAYS=(1,3,7,14,30)
LEVEL_ORDER=("A0","A1","A2","B1","B2","C1")
MIN_DELAY=timedelta(days=1)
RATINGS={"demonstrated","partial","not_demonstrated","ungraded"}
SCHEMA="""
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS taught (
    profile TEXT NOT NULL, target TEXT NOT NULL, taught_at TEXT NOT NULL,
    PRIMARY KEY(profile,target)
);
CREATE TABLE IF NOT EXISTS practice_attempts (
    id TEXT PRIMARY KEY, profile TEXT NOT NULL, target TEXT NOT NULL, task TEXT NOT NULL,
    purpose TEXT NOT NULL CHECK(purpose IN ('initial_practice','delayed_practice','retry_practice','scheduled_review')),
    presented_at TEXT NOT NULL, completed_at TEXT,
    rating TEXT, assisted INTEGER, response_sha256 TEXT, response_text TEXT,
    reviewer TEXT, notes TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_practice ON practice_attempts(profile) WHERE completed_at IS NULL;
CREATE INDEX IF NOT EXISTS practice_history ON practice_attempts(profile,target,task,presented_at);
"""

def utc(value):
    if not isinstance(value,datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Timezone-aware time required")
    return value.astimezone(timezone.utc)

def parse(value):
    return utc(datetime.fromisoformat(value))

def iso(value):
    return utc(value).isoformat(timespec="microseconds")

def check_profile(profile):
    if not isinstance(profile,str) or not profile.strip() or len(profile)>128:
        raise ValueError("Invalid profile")

def successful(row):
    return row is not None and row["completed_at"] is not None and row["rating"]=="demonstrated" and row["assisted"]==0

class PracticeCourse:
    """Build a bounded catalogue. Lexical senses have their own practice history."""
    def __init__(self,package):
        if not isinstance(package,CoursePackage):
            raise TypeError("Expected CoursePackage")
        self.package=package
        self.version=package.metadata()["version"]
        self.manifest_hash=hashlib.sha256((package.root/"manifest.json").read_bytes()).hexdigest()
        self.targets={}
        self.trajectory=load_trajectory(package.root,load(package.root,"manifest.json"),package.outcomes(),read)
        self.phase_order={oid:(p["id"],i,j) for phases in self.trajectory.values() for i,p in enumerate(phases) for j,oid in enumerate(p["outcomes"])}
        entries={e["id"]:e for e in package.list_materials()}
        for outcome in package.outcomes():
            oid=outcome["id"]
            for mid in outcome["materials"]:
                e=entries[mid]
                if e["kind"] not in ("grammar_unit","lexical_unit","skill_case","audio_unit"):
                    continue
                lesson=package.material(mid)
                tasks=package.list_tasks(mid)
                def add(tid,ts,teach,sense=None):
                    if tid in self.targets or not ts:
                        raise ValueError("Duplicate or empty practice target")
                    text_ready=e["kind"] in ("grammar_unit","lexical_unit") or (
                        e["kind"]=="skill_case" and lesson["context_kind"]=="none"
                        and all(t["modality"]=="text" and t["availability"]=="text_ready" for t in ts))
                    self.targets[tid]={"id":tid,"outcome_id":oid,"level":outcome["level"],"domain":outcome["domain"],
                        "material_id":mid,"kind":e["kind"],"tasks":ts,"teaching_required":teach,
                        "sense_id":sense,"text_ready":text_ready}
                if e["kind"]=="lexical_unit":
                    for s in lesson["senses"]:
                        sid=s["id"]
                        add(sid,[t for t in tasks if t["sense_id"]==sid],True,sid)
                    add(oid,[t for t in tasks if t["sense_id"] is None],False)
                else:
                    # Grammar retention remains ordered after transfer.
                    add(oid,tasks,True)
        review_tasks,self.review_keys=load_review_banks(package.root,load(package.root,"manifest.json"),read)
        self.review_tasks={t["sense_id"]:t for t in review_tasks}
        self.lexical_links={member["sense_id"]:member for group in package.lexical_progression()["groups"] for member in group["members"] if member["related_to"] is not None}
        self.senses_by_outcome={}
        for t in self.targets.values():
            if t["sense_id"]:
                self.senses_by_outcome.setdefault(t["outcome_id"],[]).append(t["id"])

    def phase_outcomes(self,level,phase):
        if level not in self.trajectory:
            raise ValueError("Unknown level")
        matches=[p for p in self.trajectory[level] if p["id"]==phase]
        if len(matches)!=1:
            raise ValueError("Unknown phase for selected level")
        return frozenset(matches[0]["outcomes"])

    def lesson(self,target):
        t=self.targets[target]
        lesson=self.package.material(t["material_id"])
        if t["sense_id"]:
            lesson["senses"]=[s for s in lesson["senses"] if s["id"]==t["sense_id"]]
            lesson.pop("alphabet_reference",None)
            lesson.pop("alphabet_note",None)
        return lesson

    def public_task(self,target,task_id):
        t=self.targets[target]
        task=next((tk for tk in t["tasks"] if tk["id"]==task_id),None)
        if task is None:
            task=self.review_tasks.get(target)
            if task is None or task["id"]!=task_id:
                raise KeyError(task_id)
        result=deepcopy(task)
        if t["kind"]=="skill_case" and "stimulus" not in result:
            result["stimulus"]=self.package.material(t["material_id"])["stimulus"]
        return result

class PracticeStore:
    """Separate local SQLite store; only one presented practice task per profile."""
    def __init__(self,path,course,*,retain_responses=False,clock=None):
        if not isinstance(course,PracticeCourse) or type(retain_responses) is not bool:
            raise ValueError("PracticeCourse and explicit response-retention flag required")
        self.course=course
        self.path=Path(path).resolve()
        self.retain=retain_responses
        self.clock=clock or (lambda:datetime.now(timezone.utc))
        if self.path.is_relative_to(course.package.root):
            raise ValueError("Learner database must be outside course package")
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self._connection() as db:
            db.executescript(SCHEMA)
        with self._transaction() as db:
            expected={"version":course.version,"manifest_sha256":course.manifest_hash,"schema_version":"1"}
            for k,v in expected.items():
                db.execute("INSERT OR IGNORE INTO meta VALUES (?,?)",(k,v))
                if db.execute("SELECT value FROM meta WHERE key=?",(k,)).fetchone()["value"]!=v:
                    raise ValueError("Practice database pinned to another course revision; migrate explicitly")

    @contextmanager
    def _connection(self):
        db=sqlite3.connect(self.path,timeout=10,isolation_level=None)
        db.row_factory=sqlite3.Row
        try:
            yield db
        finally:
            db.close()

    @contextmanager
    def _transaction(self):
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise

    def _now(self):
        return utc(self.clock())

    def _history(self,db,profile):
        taught={r["target"]:r["taught_at"] for r in db.execute("SELECT target,taught_at FROM taught WHERE profile=?",(profile,))}
        attempts={}
        for row in db.execute("SELECT * FROM practice_attempts WHERE profile=? ORDER BY presented_at,rowid",(profile,)):
            attempts.setdefault(row["target"],[]).append(dict(row))
        return taught,attempts

    def target_ready(self,target):
        return self.course.targets[target]["text_ready"]

    def _action(self,target,taught,attempts,now,*,dependency=False):
        t=self.course.targets[target]
        rows=attempts.get(target,[])
        def result(kind,**extra):
            return {"action":kind,"target":target,"outcome_id":t["outcome_id"],**extra}
        active=next((r for r in rows if r["completed_at"] is None),None)
        if active:
            return result("resume",attempt_id=active["id"],task=self.course.public_task(target,active["task"]),purpose=active["purpose"],previously_presented=True)
        if not self.target_ready(target):
            return result("blocked",reason="requires_audio_or_speech_runtime")
        if t["kind"]=="lexical_unit" and t["sense_id"] is None and not dependency:
            # One broad transfer task cannot establish every sense. Let it run
            # after all the unit's sense-practice stages have been observed.
            for sid in self.course.senses_by_outcome.get(t["outcome_id"],[]):
                phase=self._action(sid,taught,attempts,now,dependency=True)
                if phase["action"] not in ("review_wait","review_due") or not phase.get("initial_practice_complete"):
                    return result("blocked",reason="lexical_sense_practice_incomplete")
        if t["teaching_required"] and target not in taught:
            link=self.course.lexical_links.get(target)
            mode="new"
            if link:
                prior=self.course.targets.get(link["related_to"])
                prior_rows=attempts.get(link["related_to"],[])
                # Require the latest unassisted positive observation for every
                # previous practice item; a display or receptive-only card is not enough.
                known=prior is not None and prior["kind"]=="lexical_unit" and any(k.get("phase")=="production" for k in prior["tasks"]) and all(successful(next((r for r in reversed(prior_rows) if r["task"]==k["id"]),None)) for k in prior["tasks"])
                reviews=[r for r in prior_rows if r["purpose"]=="scheduled_review"]
                if reviews and not successful(reviews[-1]):
                    known=False
                if known and link["relation"]=="same_meaning_revisit":
                    mode="brief_revisit"
                elif known and link["relation"] in ("inflection_revisit","contrast_revisit","register_revisit"):
                    mode="targeted_extension"
                elif link["relation"]=="distinct_sense":
                    mode="distinct_sense"
                return result("teach",lesson=self.course.lesson(target),teaching_mode=mode,lexical_link=deepcopy(link),prior_practice_observed=known)
            return result("teach",lesson=self.course.lesson(target),teaching_mode=mode)
        # Reviews are observations after initial practice, never replacements
        # for the original stages. A failed review shortens spacing rather than
        # sending the learner back through an already completed lesson.
        varied=t["sense_id"] in self.course.review_tasks
        initial_rows=[r for r in rows if r["purpose"]!="scheduled_review"]
        previous_success=None
        for task in t["tasks"]:
            tid=task["id"]
            history=[r for r in initial_rows if r["task"]==tid]
            last=history[-1] if history else None
            if last and last["completed_at"] is None:
                return result("resume",attempt_id=last["id"],task=self.course.public_task(target,tid),purpose=last["purpose"],previously_presented=True)
            if task.get("phase")=="retention":
                if previous_success is None:
                    return result("blocked",reason="transfer_not_observed")
                due=previous_success+MIN_DELAY
                if now<due:
                    return result("review_wait",due_at=iso(due),initial_practice_complete=False,reason="minimum_retention_interval")
            if successful(last):
                previous_success=parse(last["completed_at"])
                continue
            if last is not None:
                due=parse(last["completed_at"])+MIN_DELAY
                if now<due:
                    return result("review_wait",due_at=iso(due),initial_practice_complete=False,reason="avoid_immediate_repetition")
                purpose="retry_practice"
            elif task.get("phase")=="retention":
                purpose="delayed_practice"
            else:
                purpose="initial_practice"
            timing={"due_at":iso(due)} if purpose in ("delayed_practice","retry_practice") else {}
            return result("practice",task=self.course.public_task(target,tid),purpose=purpose,previously_presented=bool(history),**timing)
        reviews=[r for r in rows if r["purpose"]=="scheduled_review"]
        last=reviews[-1] if reviews else initial_rows[-1]
        streak=0
        for r in reversed(reviews):
            if not successful(r):
                break
            streak+=1
        due=parse(last["completed_at"])+timedelta(days=REVIEW_DAYS[min(streak,len(REVIEW_DAYS)-1)])
        if now<due:
            return result("review_wait",due_at=iso(due),initial_practice_complete=True,reason="scheduled_spacing")
        # Prefer the least recently presented eligible context. The first two
        # tasks of a skill case are linked; never present the second alone as
        # a new review. A third, when authored, is a separate context.
        if varied:
            candidates=[self.course.review_tasks[target],t["tasks"][-1]]
            context="original_practice"
        elif t["kind"]=="skill_case":
            candidates=[t["tasks"][0]]+t["tasks"][2:]
            context="case_component"
        elif t["kind"]=="grammar_unit":
            candidates=[k for k in t["tasks"] if k.get("phase") in ("transfer","application","retention")] or [t["tasks"][-1]]
            context="productive_rotation"
        else:
            candidates=t["tasks"]
            context="original_practice"
        def last_seen(task):
            return max((r["presented_at"] for r in rows if r["task"]==task["id"]),default="")
        chosen=min(candidates,key=last_seen)
        if varied and chosen is candidates[0]:
            context="additional_authored"
        return result("review_due",task=self.course.public_task(target,chosen["id"]),purpose="scheduled_review",
                      previously_presented=bool(last_seen(chosen)),initial_practice_complete=True,
                      due_at=iso(due),review_context=context)


    def plan_target(self,profile,target):
        check_profile(profile)
        with self._connection() as db:
            taught,attempts=self._history(db,profile)
        action=self._action(target,taught,attempts,self._now())
        action["mastery_status"]="not_validated"
        return action

    def plan(self,profile,level,domain=None,*,prefer_new=False):
        """One recommended action; caller may reserve a bounded review budget."""
        check_profile(profile)
        now=self._now()
        with self._connection() as db:
            taught,attempts=self._history(db,profile)
        active=next((r for rows in attempts.values() for r in rows if r["completed_at"] is None),None)
        if active:
            a=self._action(active["target"],taught,attempts,now)
            return {**a,"mastery_status":"not_validated"}
        targets=[t["id"] for t in self.course.targets.values() if t["level"]==level and (domain is None or t["domain"]==domain)]
        if not targets:
            raise ValueError("Unknown or empty level/domain")
        due,new,waiting,blocked=[],[],[],[]
        for target in targets:
            a=self._action(target,taught,attempts,now)
            kind=a["action"]
            if kind=="review_due" or kind=="practice" and a["purpose"] in ("delayed_practice","retry_practice"):
                due.append(a)
            elif kind in ("teach","practice"):
                new.append(a)
            elif kind=="review_wait":
                waiting.append(a)
            else:
                blocked.append(a)
        # Prefer an already introduced target over endlessly introducing cards.
        new.sort(key=lambda a:a["action"]=="teach")
        choices=(new+due) if prefer_new else (due+new)
        if choices:
            return {**choices[0],"mastery_status":"not_validated"}
        return {"action":"no_ready_task","waiting":len(waiting),"blocked":len(blocked),
                "next_due_at":min((a["due_at"] for a in waiting),default=None),"mastery_status":"not_validated"}

    def plan_session(self,profile,level,domain=None,*,started_at,max_reviews=12,max_new_targets=6,conversation_first=False,max_text_drills=None,phase=None):
        """One recommendation for a bounded session with cumulative reviews.

        Counts actual presentations and introductions in the local ledger from a
        caller-supplied fixed session start. Earlier levels contribute due work,
        never fresh introductions. Not a reservation or a proficiency decision.
        Session boundaries and total time remain the caller's responsibility.
        """
        check_profile(profile)
        if level not in LEVEL_ORDER:
            raise ValueError("Unknown level")
        if type(max_reviews) is not int or type(max_new_targets) is not int or not 0<=max_reviews<=500 or not 0<=max_new_targets<=500:
            raise ValueError("Invalid session budgets")
        if type(conversation_first) is not bool or max_text_drills is not None and (type(max_text_drills) is not int or not 0<=max_text_drills<=500):
            raise ValueError("Invalid conversation pacing")
        scope=self.course.phase_outcomes(level,phase) if phase is not None else None
        now=self._now()
        start=utc(started_at)
        if start>now:
            raise ValueError("Session starts in the future")
        start_text=iso(start)
        with self._connection() as db:
            taught,attempts=self._history(db,profile)
        # Budget is based on actual recorded presentations, not how many times
        # the caller asks for a recommendation. Resuming doesn't consume again.
        review_purposes={"scheduled_review","delayed_practice","retry_practice"}
        used_reviews=sum(r["purpose"] in review_purposes and r["presented_at"]>=start_text
                         for rows in attempts.values() for r in rows)
        oral_modes={"speech","say","hear","hear_say"}
        def is_oral(task):
            return task["modality"] in oral_modes
        text_count=oral_count=0
        for tid,rows in attempts.items():
            for row in rows:
                if row["presented_at"]>=start_text:
                    if is_oral(self.course.public_task(tid,row["task"])):
                        oral_count+=1
                    else:
                        text_count+=1
        prefer_oral=conversation_first and text_count>=2*oral_count+2
        text_capped=max_text_drills is not None and text_count>=max_text_drills
        introduced={t:at for t,at in taught.items()}
        for tid,rows in attempts.items():
            first=min(r["presented_at"] for r in rows)
            introduced[tid]=min(introduced.get(tid,first),first)
        used_new=sum(at>=start_text for at in introduced.values())
        meta={"session_started_at":start_text,"review_presentations":used_reviews,
              "new_targets_started":used_new,"max_reviews":max_reviews,
              "max_new_targets":max_new_targets,"text_presentations":text_count,"oral_presentations":oral_count,
              "max_text_drills":max_text_drills,"conversation_first":conversation_first,"phase_scope":phase,"mastery_status":"not_validated"}
        active=next((r for rows in attempts.values() for r in rows if r["completed_at"] is None),None)
        if active:
            if scope is not None and self.course.targets[active["target"]]["outcome_id"] not in scope:
                return {"action":"resolve_phase_attempt","reason":"active_practice_outside_phase",
                        "attempt_id":active["id"],"target":active["target"],**meta}
            return {**self._action(active["target"],taught,attempts,now),**meta}
        current=LEVEL_ORDER.index(level)
        targets=[t for t in self.course.targets.values()
                 if LEVEL_ORDER.index(t["level"])<=current and (domain is None or t["domain"]==domain)
                 and (scope is None or t["outcome_id"] in scope)]
        if not any(t["level"]==level for t in targets):
            raise ValueError("Unknown or empty level/domain")
        if domain is None:
            # Fresh introductions rotate by number already introduced in each
            # outcome, rather than exhausting a whole lexical unit or domain.
            # Earlier phase gets preference, not a hard prerequisite.
            counts={}
            for tid in introduced:
                if tid in self.course.targets:
                    oid=self.course.targets[tid]["outcome_id"]
                    counts[oid]=counts.get(oid,0)+1
            targets.sort(key=lambda t:(LEVEL_ORDER.index(t["level"]),
                self.course.phase_order[t["outcome_id"]][1],
                counts.get(t["outcome_id"],0),
                self.course.phase_order[t["outcome_id"]][2]))
        due,continuing,new,waiting=[],[],[],[]
        fresh_modes=set()
        pacing_blocked=0
        def action_oral(action):
            return is_oral(action.get("task") or self.course.targets[action["target"]]["tasks"][0])
        blocked=0
        new_available=False
        for t in targets:
            tid=t["id"]
            known=tid in introduced
            if t["level"]!=level and not known:
                continue
            # An unintroduced, teachable target cannot produce a due review.
            # Only materialize the first fresh candidate, not hundreds of cards.
            fresh_mode=is_oral(t["tasks"][0]) if conversation_first or max_text_drills is not None else False
            if not known and t["teaching_required"] and self.target_ready(tid) and (fresh_mode in fresh_modes or used_new>=max_new_targets):
                new_available=True
                continue
            action=self._action(tid,taught,attempts,now)
            kind=action["action"]
            if kind in ("teach","practice","review_due") and text_capped and not action_oral(action):
                pacing_blocked+=1
                continue
            if kind=="review_due" or kind=="practice" and action["purpose"] in review_purposes:
                due.append(action)
            elif kind in ("teach","practice") and t["level"]==level:
                if known:
                    continuing.append(action)
                else:
                    new_available=True
                    if used_new<max_new_targets:
                        new.append(action)
                        fresh_modes.add(fresh_mode)
            elif kind=="review_wait":
                waiting.append(action)
            elif kind=="blocked":
                blocked+=1
        due.sort(key=lambda a:a["due_at"])
        info={**meta,"review_backlog":len(due),"waiting":len(waiting),"blocked":blocked,
              "next_due_at":min((a["due_at"] for a in waiting),default=None),"pacing_blocked":pacing_blocked}
        if due and used_reviews<max_reviews:
            chosen=next((a for a in due if action_oral(a)),due[0]) if prefer_oral else due[0]
            return {**chosen,**info}
        if prefer_oral:
            candidates=continuing+(new if used_new<max_new_targets else [])
            if candidates:
                # Conversation preference is local to the earliest available
                # phase, not permission to jump to unrelated new topics.
                earliest=min(self.course.phase_order[a["outcome_id"]][1] for a in candidates)
                oral=next((a for a in candidates if action_oral(a) and self.course.phase_order[a["outcome_id"]][1]==earliest),None)
                if oral:
                    return {**oral,**info,"trajectory_phase":self.course.phase_order[oral["outcome_id"]][0]}
        if continuing:
            chosen=continuing[0]
            return {**chosen,**info,"trajectory_phase":self.course.phase_order[chosen["outcome_id"]][0]}
        if new and used_new<max_new_targets:
            chosen=new[0]
            return {**chosen,**info,"trajectory_phase":self.course.phase_order[chosen["outcome_id"]][0]}
        return {"action":"no_ready_task","reason":"session_budget_exhausted"
                if pacing_blocked or (due and used_reviews>=max_reviews) or (new_available and used_new>=max_new_targets)
                else "no_eligible_target",**info}

    def _check_diagnostic_access(self,db,profile):
        # Shared learner database: BEGIN IMMEDIATE serializes both routes.
        tables={r["name"] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name IN ('exposures','unified_forms')")}
        if "unified_forms" in tables and db.execute("SELECT 1 FROM unified_forms WHERE profile=? AND status='active'",(profile,)).fetchone():
            raise ValueError("Resume or abandon active exam form")
        if "exposures" in tables and db.execute("SELECT 1 FROM exposures WHERE profile=? AND completed_at IS NULL",(profile,)).fetchone():
            raise ValueError("Resume or finish active diagnostic")

    def mark_taught(self,profile,target):
        check_profile(profile)
        now=self._now()
        with self._transaction() as db:
            self._check_diagnostic_access(db,profile)
            taught,attempts=self._history(db,profile)
            if self._action(target,taught,attempts,now)["action"]!="teach":
                raise ValueError("Target is not awaiting teaching")
            db.execute("INSERT INTO taught VALUES (?,?,?)",(profile,target,iso(now)))

    def present(self,profile,target):
        check_profile(profile)
        now=self._now()
        with self._transaction() as db:
            self._check_diagnostic_access(db,profile)
            taught,attempts=self._history(db,profile)
            active=next((r for rows in attempts.values() for r in rows if r["completed_at"] is None),None)
            a=self._action(target,taught,attempts,now)
            if active:
                if active["target"]!=target or a["action"]!="resume":
                    raise ValueError("Resume or finish current practice attempt")
                return a
            if a["action"] not in ("practice","review_due"):
                raise ValueError("No task ready for this target")
            aid=uuid.uuid4().hex
            db.execute("INSERT INTO practice_attempts(id,profile,target,task,purpose,presented_at) VALUES (?,?,?,?,?,?)",
                       (aid,profile,target,a["task"]["id"],a["purpose"],iso(now)))
        return {**a,"attempt_id":aid}

    def record(self,profile,attempt_id,*,response,rating,assisted,reviewer,notes):
        check_profile(profile)
        now=self._now()
        if rating not in RATINGS or type(assisted) is not bool or not isinstance(response,str) or len(response)>20000:
            raise ValueError("Invalid practice observation")
        if rating!="ungraded" and not response.strip():
            raise ValueError("A graded observation requires actual response text")
        if not isinstance(reviewer,str) or not reviewer.strip() or not isinstance(notes,str) or not notes.strip():
            raise ValueError("Reviewer and evidence notes required")
        with self._transaction() as db:
            row=db.execute("SELECT * FROM practice_attempts WHERE id=? AND profile=?",(attempt_id,profile)).fetchone()
            if row is None:
                raise KeyError("Unknown attempt for this profile")
            if row["completed_at"] is not None:
                raise ValueError("Attempt already completed")
            if not self.course.targets[row["target"]]["text_ready"]:
                raise ValueError("Non-text practice requires modality evidence")
            if now<parse(row["presented_at"]):
                raise ValueError("Clock precedes presentation")
            sha=hashlib.sha256(response.encode("utf-8")).hexdigest()
            db.execute("UPDATE practice_attempts SET completed_at=?,rating=?,assisted=?,response_sha256=?,response_text=?,reviewer=?,notes=? WHERE id=?",
                       (iso(now),rating,int(assisted),sha,response if self.retain else None,reviewer,notes,attempt_id))
        return {"status":"provisional_practice_observation","mastery_status":"not_validated"}

    def observation_snapshot(self,profile):
        """Read teaching and practice observations without exposing response text or notes."""
        check_profile(profile)
        with self._connection() as db:
            db.execute("BEGIN")
            taught,attempts=self._history(db,profile)
            db.execute("COMMIT")
        fields=("id","target","task","purpose","presented_at","completed_at","rating","assisted")
        return {"taught":taught,"attempts":{tid:[{k:r[k] for k in fields} for r in rows] for tid,rows in attempts.items()}}

    def history(self,profile,target=None):
        check_profile(profile)
        with self._connection() as db:
            if target is None:
                rows=db.execute("SELECT * FROM practice_attempts WHERE profile=? ORDER BY presented_at,rowid",(profile,)).fetchall()
            else:
                rows=db.execute("SELECT * FROM practice_attempts WHERE profile=? AND target=? ORDER BY presented_at,rowid",(profile,target)).fetchall()
        return [dict(r) for r in rows]

    def delete_profile(self,profile):
        check_profile(profile)
        with self._transaction() as db:
            db.execute("DELETE FROM practice_attempts WHERE profile=?",(profile,))
            db.execute("DELETE FROM taught WHERE profile=?",(profile,))
