"""Offline grammar diagnostic pairs and a separate, version-pinned exposure ledger.

Only presentations through this ledger are tracked. External exposure, content quality,
calibration, speaking and mastery are not established by this prototype.
"""
from pathlib import Path
from copy import deepcopy
from contextlib import contextmanager
from datetime import datetime,timezone,timedelta
import hashlib
import sqlite3
import uuid
if __package__:
    from .reader import CoursePackage
    from .validate import load,read,LEVELS
    from .grammar_diagnostic_schema import checked,load_delayed
    from .checkpoint_schema import read_checked
    from .remaining_diagnostic_schema import load_remaining
else:
    from reader import CoursePackage
    from validate import load,read,LEVELS
    from grammar_diagnostic_schema import checked,load_delayed
    from checkpoint_schema import read_checked
    from remaining_diagnostic_schema import load_remaining

MIN_DELAY=timedelta(days=7)
RATINGS={"demonstrated","partial","not_demonstrated","ungraded"}
EXPOSURE_COLUMNS="id,profile,outcome,stage,task,presented_at,completed_at,rating,assisted,response_sha256,reviewer"
EXPOSURE_TABLE="""
CREATE TABLE IF NOT EXISTS {table}(
 id TEXT PRIMARY KEY,profile TEXT NOT NULL,outcome TEXT NOT NULL,
 stage TEXT NOT NULL CHECK(stage IN ('initial','delayed')),task TEXT NOT NULL,
 presented_at TEXT NOT NULL,completed_at TEXT,rating TEXT,assisted INTEGER,
 response_sha256 TEXT,reviewer TEXT,
 UNIQUE(profile,task)
);
"""
EXPOSURE_INDEXES=(
    "CREATE UNIQUE INDEX IF NOT EXISTS one_active_diagnostic ON exposures(profile) WHERE completed_at IS NULL",
    "CREATE INDEX IF NOT EXISTS diagnostic_stage_history ON exposures(profile,outcome,stage,presented_at)",
)
SCHEMA="""
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
"""+EXPOSURE_TABLE.format(table="exposures")+";\n".join(EXPOSURE_INDEXES)+""";
CREATE TABLE IF NOT EXISTS unified_forms(
 id TEXT PRIMARY KEY, profile TEXT NOT NULL, form_id TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('active','complete','abandoned')),
 created_at TEXT NOT NULL, closed_at TEXT, UNIQUE(profile,form_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_unified_form ON unified_forms(profile) WHERE status='active';
CREATE TABLE IF NOT EXISTS unified_form_items(
 form_attempt_id TEXT NOT NULL REFERENCES unified_forms(id), position INTEGER NOT NULL,
 outcome TEXT NOT NULL, task TEXT NOT NULL, exposure_id TEXT UNIQUE REFERENCES exposures(id),
 PRIMARY KEY(form_attempt_id,position), UNIQUE(form_attempt_id,task)
);
"""
def utc(value):
    if not isinstance(value,datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Timezone-aware clock required")
    return value.astimezone(timezone.utc)
def stamp(value):
    return utc(value).isoformat(timespec="microseconds")
def profile_ok(profile):
    if not isinstance(profile,str) or not profile.strip() or len(profile)>128:
        raise ValueError("Invalid profile")

class TextDiagnostic:
    DOMAINS=("grammar","lexis","reading","writing","listening","speaking","phonology","pragmatics","integration")
    def __init__(self,root=None,*,allow_draft=False):
        self.package=CoursePackage(root,allow_draft=allow_draft)
        self.root=self.package.root
        self.manifest=load(self.root,"manifest.json")
        self.version=self.manifest["version"]
        self.manifest_hash=hashlib.sha256((self.root/"manifest.json").read_bytes()).hexdigest()
        outcomes={o["id"]:o for o in self.package.outcomes()}
        tasks,keys=[],[]
        for domain in self.DOMAINS:
            if domain not in ("grammar","lexis","reading","writing"):
                continue
            ts,ks=load_delayed(self.root,self.manifest,outcomes,read,LEVELS,domain=domain)
            tasks.extend(ts)
            keys.extend(ks)
        if set(self.DOMAINS)-{"grammar","lexis","reading","writing"}:
            remaining,private=load_remaining(self.root,self.manifest,outcomes,read)
            selected=[t for t in remaining if t["domain"] in self.DOMAINS and t["modality"]=="text"]
            selected_ids={t["id"] for t in selected}
            tasks.extend(selected)
            keys.extend(k for k in private if k["task_id"] in selected_ids)
        self._blocked={}
        self._tasks={}
        self._keys={}
        self._pairs={}
        def add_initial(t,k):
            oid=t["outcome_id"]
            if t["domain"] not in self.DOMAINS:
                return
            if oid in self._pairs or oid in self._blocked:
                raise ValueError("Duplicate initial diagnostic")
            if t["modality"]!="text":
                self._blocked[oid]=t["modality"]
                return
            self._pairs[oid]={"initial":t["id"]}
            self._tasks[t["id"]]={name:deepcopy(t[name]) for name in ("id","outcome_id","domain","modality","stimulus","prompt","assistance","availability")}
            self._keys[t["id"]]={name:deepcopy(k[name]) for name in ("task_id","outcome_id","criterion","dimensions","status")}
        scorer={x["assessment_id"]:x for x in self.manifest["assessment_scoring"]}
        for e in self.manifest["assessments"]:
            form=checked(self.root,e["path"],e["sha256"],read)
            se=scorer[e["id"]]
            ks={k["task_id"]:k for k in checked(self.root,se["path"],se["sha256"],read)["keys"]}
            for t in form["tasks"]:
                add_initial(t,ks[t["id"]])
        for e in self.manifest["checkpoint_banks"]:
            ks={k["task_id"]:k for k in read_checked(self.root,e,read,private=True)["keys"]}
            for t in read_checked(self.root,e,read)["tasks"]:
                add_initial(t,ks[t["id"]])
        if set(self._pairs)|set(self._blocked)!={o["id"] for o in outcomes.values() if o["domain"] in self.DOMAINS}:
            raise ValueError("Missing initial diagnostic coverage")
        for t in tasks:
            self._pairs[t["outcome_id"]]["delayed"]=t["id"]
            self._tasks[t["id"]]={name:deepcopy(t[name]) for name in ("id","outcome_id","domain","modality","stimulus","prompt","assistance","availability")}
        self._keys.update({k["task_id"]:{name:deepcopy(k[name]) for name in ("task_id","outcome_id","criterion","dimensions","status")} for k in keys})
        if any("delayed" not in p for p in self._pairs.values()):
            raise ValueError("Missing delayed text pair")
    def coverage(self):
        return {"initial":len(self._pairs),"paired":sum("delayed" in p for p in self._pairs.values()),"status":"draft_not_calibrated"}
    def blocked_outcomes(self):
        return deepcopy(self._blocked)
    def task_id(self,outcome,stage):
        if outcome in self._blocked:
            raise ValueError("Requires "+self._blocked[outcome]+" runtime; text substitution not permitted")
        if stage not in ("initial","delayed"):
            raise ValueError("Unknown diagnostic stage")
        try:
            return self._pairs[outcome][stage]
        except KeyError:
            raise ValueError("No diagnostic item for requested outcome/stage") from None
    def stage_task_ids(self,outcome,stage):
        """Base catalogue exposes only the immutable original item."""
        return (self.task_id(outcome,stage),)
    def public_task(self,task_id):
        return deepcopy(self._tasks[task_id])
    def scorer_reference(self,task_id):
        return deepcopy(self._keys[task_id])

class GrammarDiagnostic(TextDiagnostic):
    DOMAINS=("grammar",)

class LexicalDiagnostic(TextDiagnostic):
    DOMAINS=("lexis",)

class ReadingWritingDiagnostic(TextDiagnostic):
    DOMAINS=("reading","writing")

class ExposureStore:
    """Immutable exposures, one active per profile and one use per task ID.

    Base present() still reserves the original item only; trusted unified
    recovery uses the same ledger and never changes earlier observations.
    """
    def __init__(self,path,diagnostic,*,clock=None):
        if not isinstance(diagnostic,TextDiagnostic):
            raise TypeError("TextDiagnostic required")
        self.diagnostic=diagnostic
        self.path=Path(path).resolve()
        if self.path.is_relative_to(diagnostic.root):
            raise ValueError("Exposure database must be outside course")
        self.path.parent.mkdir(parents=True,exist_ok=True)
        self.clock=clock or (lambda:datetime.now(timezone.utc))
        with self._connection() as db:
            db.executescript(SCHEMA)
        with self._transaction() as db:
            for k,v in {"version":diagnostic.version,"manifest_sha256":diagnostic.manifest_hash,"schema_version":"1"}.items():
                db.execute("INSERT OR IGNORE INTO meta VALUES (?,?)",(k,v))
                if db.execute("SELECT value FROM meta WHERE key=?",(k,)).fetchone()["value"]!=v:
                    raise ValueError("Exposure database pinned to another course revision")
            self._migrate_exposure_schema(db)
    def _migrate_exposure_schema(self,db):
        """Remove only the obsolete stage uniqueness; preserve IDs and links.

        The shared practice meta schema_version stays 1. SQLite foreign keys
        are off on this connection; the rebuild is a single transaction and
        checks all existing exposure references before setting its own marker.
        """
        marker=db.execute("SELECT value FROM meta WHERE key='diagnostic_schema_version'").fetchone()
        if marker and marker["value"]!="2":
            raise ValueError("Unknown diagnostic schema version")
        unique=[]
        for ix in db.execute("PRAGMA index_list(exposures)"):
            if ix["unique"] and not ix["partial"]:
                unique.append(tuple(r["name"] for r in db.execute("SELECT name FROM pragma_index_info(?) ORDER BY seqno",(ix["name"],))))
        if ("profile","task") not in unique:
            raise ValueError("Missing diagnostic task uniqueness")
        legacy=("profile","outcome","stage") in unique
        if legacy:
            if marker or db.execute("PRAGMA foreign_keys").fetchone()[0]:
                raise ValueError("Incompatible diagnostic schema migration")
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='exposures_v2'").fetchone():
                raise ValueError("Unexpected unfinished diagnostic migration")
            db.execute(EXPOSURE_TABLE.format(table="exposures_v2"))
            db.execute(f"INSERT INTO exposures_v2(rowid,{EXPOSURE_COLUMNS}) SELECT rowid,{EXPOSURE_COLUMNS} FROM exposures")
            db.execute("DROP TABLE exposures")
            db.execute("ALTER TABLE exposures_v2 RENAME TO exposures")
            for sql in EXPOSURE_INDEXES:
                db.execute(sql)
            for table,column in (("unified_form_items","exposure_id"),
                                 ("modality_observations","exposure_id"),
                                 ("diagnostic_playbacks","exposure_id")):
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
                    if db.execute(f"SELECT 1 FROM {table} AS child LEFT JOIN exposures e ON e.id=child.{column} WHERE child.{column} IS NOT NULL AND e.id IS NULL LIMIT 1").fetchone():
                        raise ValueError("Diagnostic migration would leave a dangling exposure link")
        db.execute("INSERT OR IGNORE INTO meta VALUES ('diagnostic_schema_version','2')")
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
    def _check_presentation(self,task):
        if task["modality"]!="text":
            raise ValueError("Non-text diagnostic requires modality-aware store")
    def _check_practice_access(self,db,profile):
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='practice_attempts'").fetchone() and db.execute("SELECT 1 FROM practice_attempts WHERE profile=? AND completed_at IS NULL",(profile,)).fetchone():
            raise ValueError("Resume or finish active practice")

    def _active_form(self,db,profile):
        return db.execute("SELECT * FROM unified_forms WHERE profile=? AND status='active'",(profile,)).fetchone()
    def _check_form_access(self,db,profile,form_attempt_id,exposure_id=None):
        active=self._active_form(db,profile)
        if active and active["id"]!=form_attempt_id:
            raise ValueError("Resume or abandon active exam form")
        if form_attempt_id is not None and (not active or active["id"]!=form_attempt_id):
            raise ValueError("Unknown or closed exam form")
        if exposure_id is not None:
            owner=db.execute("SELECT form_attempt_id FROM unified_form_items WHERE exposure_id=?",(exposure_id,)).fetchone()
            if owner and owner["form_attempt_id"]!=form_attempt_id:
                raise ValueError("Exam task requires its form session")
            if form_attempt_id is not None and not owner:
                raise ValueError("Exposure does not belong to exam form")
    def _check_delayed_initial(self,db,initial,task_id,form_attempt_id):
        pass  # Extended stores may require stronger evidence for specific routes.
    def present(self,profile,outcome,stage):
        return self._present(profile,outcome,stage)
    def _present(self,profile,outcome,stage,*,form_attempt_id=None):
        profile_ok(profile)
        task_id=self.diagnostic.task_id(outcome,stage)
        self._check_presentation(self.diagnostic.public_task(task_id))
        now=utc(self.clock())
        with self._transaction() as db:
            self._check_practice_access(db,profile)
            self._check_form_access(db,profile,form_attempt_id)
            item=None
            if form_attempt_id is not None:
                item=db.execute("SELECT i.* FROM unified_form_items i LEFT JOIN exposures e ON e.id=i.exposure_id WHERE i.form_attempt_id=? AND (i.exposure_id IS NULL OR e.completed_at IS NULL) ORDER BY i.position LIMIT 1",(form_attempt_id,)).fetchone()
                if not item or stage!="initial" or item["outcome"]!=outcome or item["task"]!=task_id:
                    raise ValueError("Only next exam task may be presented")
            old=db.execute("SELECT * FROM exposures WHERE profile=? AND outcome=? AND stage=? ORDER BY presented_at DESC,rowid DESC LIMIT 1",(profile,outcome,stage)).fetchone()
            if old:
                if old["completed_at"] is not None:
                    raise ValueError("Diagnostic already exposed and closed")
                self._check_form_access(db,profile,form_attempt_id,old["id"])
                if old["task"] not in self.diagnostic.stage_task_ids(outcome,stage) or (form_attempt_id is not None and old["task"]!=task_id):
                    raise ValueError("Diagnostic task identity mismatch")
                return {"attempt_id":old["id"],"task":self.diagnostic.public_task(old["task"]),"resumed":True,"fresh_within_ledger":False,"mastery_status":"not_validated"}
            if db.execute("SELECT 1 FROM exposures WHERE profile=? AND completed_at IS NULL",(profile,)).fetchone():
                raise ValueError("Finish or abandon active diagnostic")
            if stage=="delayed":
                initial=db.execute("SELECT e.*,f.status AS form_status FROM exposures e LEFT JOIN unified_form_items i ON i.exposure_id=e.id LEFT JOIN unified_forms f ON f.id=i.form_attempt_id WHERE e.profile=? AND e.outcome=? AND e.stage='initial' ORDER BY e.presented_at DESC,e.rowid DESC LIMIT 1",(profile,outcome)).fetchone()
                if not initial or not initial["completed_at"] or not initial["response_sha256"] or initial["form_status"] not in (None,"complete"):
                    raise ValueError("Completed initial response required")
                self._check_delayed_initial(db,initial,task_id,form_attempt_id)
                due=datetime.fromisoformat(initial["completed_at"])+MIN_DELAY
                if now<due:
                    raise ValueError("Delayed diagnostic not due until "+stamp(due))
            aid=uuid.uuid4().hex
            db.execute("INSERT INTO exposures(id,profile,outcome,stage,task,presented_at) VALUES (?,?,?,?,?,?)",(aid,profile,outcome,stage,task_id,stamp(now)))
            if item is not None:
                db.execute("UPDATE unified_form_items SET exposure_id=? WHERE form_attempt_id=? AND position=?",(aid,form_attempt_id,item["position"]))
            return {"attempt_id":aid,"task":self.diagnostic.public_task(task_id),"resumed":False,"fresh_within_ledger":True,"mastery_status":"not_validated"}
    def record(self,profile,attempt_id,*,response,rating,assisted,reviewer):
        return self._record(profile,attempt_id,response=response,rating=rating,assisted=assisted,reviewer=reviewer)
    def _record(self,profile,attempt_id,*,response,rating,assisted,reviewer,form_attempt_id=None):
        profile_ok(profile)
        if rating not in RATINGS or type(assisted) is not bool or not isinstance(response,str) or len(response)>20000 or not isinstance(reviewer,str) or not reviewer.strip():
            raise ValueError("Invalid diagnostic observation")
        if rating!="ungraded" and not response.strip():
            raise ValueError("Actual response required")
        now=utc(self.clock())
        digest=hashlib.sha256(response.encode("utf-8")).hexdigest() if response.strip() else None
        with self._transaction() as db:
            row=db.execute("SELECT * FROM exposures WHERE id=? AND profile=?",(attempt_id,profile)).fetchone()
            if not row or row["completed_at"] is not None:
                raise ValueError("Unknown or closed diagnostic")
            self._check_form_access(db,profile,form_attempt_id,attempt_id)
            tid=row["task"]
            if tid not in self.diagnostic.stage_task_ids(row["outcome"],row["stage"]) or self.diagnostic.public_task(tid)["modality"]!="text":
                raise ValueError("Non-text diagnostic requires modality evidence")
            if now<datetime.fromisoformat(row["presented_at"]):
                raise ValueError("Completion before presentation")
            db.execute("UPDATE exposures SET completed_at=?,rating=?,assisted=?,response_sha256=?,reviewer=? WHERE id=?",(stamp(now),rating,int(assisted),digest,reviewer,attempt_id))
        return {"rating":rating,"assisted":assisted,"independent_positive_candidate":rating=="demonstrated" and not assisted and digest is not None,"mastery_status":"not_validated"}
    def abandon(self,profile,attempt_id):
        return self.record(profile,attempt_id,response="",rating="ungraded",assisted=False,reviewer="abandoned")
    def history(self,profile,outcome):
        profile_ok(profile)
        with self._connection() as db:
            rows=db.execute("SELECT e.*,f.status AS form_status FROM exposures e LEFT JOIN unified_form_items i ON i.exposure_id=e.id LEFT JOIN unified_forms f ON f.id=i.form_attempt_id WHERE e.profile=? AND e.outcome=? ORDER BY e.presented_at,e.rowid",(profile,outcome))
            result=[]
            for row in rows:
                r=dict(row)
                if r.pop("form_status") in ("active","abandoned"):
                    r["rating"]="ungraded" if r["completed_at"] else None
                    r["response_sha256"]=None
                    r["reviewer"]=None
                    r["assisted"]=None
                result.append(r)
            return result
