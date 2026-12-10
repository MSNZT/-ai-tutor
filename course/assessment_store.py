"""Local durable draft assessment sessions. No app dependencies or level promotion.

Trusted examiner adapter only. Hashes establish byte integrity, not the truth
of modality labels, acoustic scores or reviewer assertions. No network.
"""
from contextlib import contextmanager
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import uuid
if __package__:
    from .assessment import AssessmentPackage
else:
    from assessment import AssessmentPackage

SCHEMA="""
CREATE TABLE IF NOT EXISTS attempts (
    id TEXT PRIMARY KEY, profile TEXT NOT NULL, form_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('active','complete','abandoned')),
    session TEXT NOT NULL, presented_task TEXT, created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_attempt ON attempts(profile) WHERE status='active';
CREATE INDEX IF NOT EXISTS profile_form_history ON attempts(profile,form_id);
CREATE TABLE IF NOT EXISTS artifacts (
    profile TEXT NOT NULL, kind TEXT NOT NULL, sha256 TEXT NOT NULL,
    payload BLOB NOT NULL, created_at TEXT NOT NULL,
    PRIMARY KEY(profile,kind,sha256)
);
"""
KINDS={"written_response","reviewed_audio","playback_log","speech_recording","acoustic_or_human_review","turn_history"}

def now():
    return datetime.now(timezone.utc).isoformat()

def check_profile(profile):
    if not isinstance(profile,str) or not profile.strip() or len(profile)>128:
        raise ValueError("Invalid local profile identifier")

def dumps(data):
    return json.dumps(data,ensure_ascii=False,separators=(",",":"),allow_nan=False)

class AssessmentStore:
    def __init__(self,path,package,*,consent_to_store_artifacts=False):
        if not isinstance(package,AssessmentPackage):
            raise TypeError("Expected AssessmentPackage")
        if type(consent_to_store_artifacts) is not bool:
            raise ValueError("Explicit local artifact consent required")
        self.package=package
        self.consent=consent_to_store_artifacts
        self.path=Path(path).resolve()
        if self.path.is_relative_to(package.root):
            raise ValueError("Learner database must be outside course package")
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self._connection() as db:
            db.executescript(SCHEMA)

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

    def _get(self,db,profile,attempt_id):
        check_profile(profile)
        row=db.execute("SELECT * FROM attempts WHERE id=? AND profile=?",(attempt_id,profile)).fetchone()
        if row is None:
            raise KeyError("Unknown attempt for this profile")
        return row

    def _active(self,db,profile,attempt_id):
        row=self._get(db,profile,attempt_id)
        if row["status"]!="active":
            raise ValueError("Attempt is not active")
        return row,json.loads(row["session"])

    def start(self,profile,form_id):
        check_profile(profile)
        with self._transaction() as db:
            if db.execute("SELECT 1 FROM attempts WHERE profile=? AND status='active'",(profile,)).fetchone():
                raise ValueError("Resume or abandon existing active attempt")
            # Deliberately conservative: even abandoned or older revisions count
            # as exposure. This assumes all exam exposure passes through this store.
            exposed=db.execute("SELECT 1 FROM attempts WHERE profile=? AND form_id=?",(profile,form_id)).fetchone() is not None
            session=self.package.begin(form_id,previously_exposed=exposed)
            aid=uuid.uuid4().hex
            stamp=now()
            db.execute("INSERT INTO attempts VALUES (?,?,?,?,?,?,?,?)",(aid,profile,form_id,"active",dumps(session),None,stamp,stamp))
        return aid

    def active_attempt(self,profile):
        check_profile(profile)
        with self._connection() as db:
            row=db.execute("SELECT id FROM attempts WHERE profile=? AND status='active'",(profile,)).fetchone()
        return row["id"] if row else None

    def present(self,profile,attempt_id):
        with self._transaction() as db:
            row,session=self._active(db,profile,attempt_id)
            task=self.package.next_task(session)
            if task is None:
                raise ValueError("Attempt already has all submissions")
            if row["presented_task"] not in (None,task["id"]):
                raise ValueError("Presentation state mismatch")
            db.execute("UPDATE attempts SET presented_task=?,updated_at=? WHERE id=?",(task["id"],now(),attempt_id))
        return task

    def put_artifact(self,profile,kind,payload):
        check_profile(profile)
        if not self.consent:
            raise ValueError("Local artifact storage consent required")
        if kind not in KINDS or not isinstance(payload,bytes) or not 0<len(payload)<=64*1024*1024:
            raise ValueError("Invalid artifact kind or size")
        sha=hashlib.sha256(payload).hexdigest()
        with self._transaction() as db:
            db.execute("INSERT OR IGNORE INTO artifacts VALUES (?,?,?,?,?)",(profile,kind,sha,payload,now()))
        return sha

    def submit(self,profile,attempt_id,observation):
        with self._transaction() as db:
            row,session=self._active(db,profile,attempt_id)
            task=self.package.next_task(session)
            if task is None or row["presented_task"]!=task["id"]:
                raise ValueError("Present current task before submitting")
            if observation.get("task_id")!=task["id"]:
                raise ValueError("Observation does not match presented task")
            if not isinstance(observation.get("artifacts"),dict):
                raise ValueError("Invalid artifact references")
            for kind,sha in observation["artifacts"].items():
                artifact=db.execute("SELECT payload FROM artifacts WHERE profile=? AND kind=? AND sha256=?",(profile,kind,sha)).fetchone()
                if artifact is None or hashlib.sha256(artifact["payload"]).hexdigest()!=sha:
                    raise ValueError("Missing or corrupt local artifact")
            updated=self.package.submit(session,observation)
            status="complete" if self.package.next_task(updated) is None else "active"
            db.execute("UPDATE attempts SET session=?,status=?,presented_task=NULL,updated_at=? WHERE id=?",(dumps(updated),status,now(),attempt_id))
        return status

    def report(self,profile,attempt_id):
        with self._connection() as db:
            row=self._get(db,profile,attempt_id)
            if row["status"]!="complete":
                raise ValueError("Report withheld until attempt complete")
            session=json.loads(row["session"])
            # Detect corruption or deletion after submission too.
            for observation in session["submitted"]:
                for kind,sha in list(observation["artifacts"].items()):
                    artifact=db.execute("SELECT payload FROM artifacts WHERE profile=? AND kind=? AND sha256=?",(profile,kind,sha)).fetchone()
                    if artifact is None or hashlib.sha256(artifact["payload"]).hexdigest()!=sha:
                        del observation["artifacts"][kind]
        return self.package.diagnostic_report(session)

    def abandon(self,profile,attempt_id):
        with self._transaction() as db:
            self._active(db,profile,attempt_id)
            db.execute("UPDATE attempts SET status='abandoned',updated_at=? WHERE id=?",(now(),attempt_id))

    def history(self,profile):
        check_profile(profile)
        with self._connection() as db:
            rows=db.execute("SELECT id,form_id,status,created_at,updated_at FROM attempts WHERE profile=? ORDER BY created_at,id",(profile,)).fetchall()
        return [dict(row) for row in rows]

    def delete_profile(self,profile):
        """Explicit deletion of local assessment history and stored artifacts.

        SQLite/OS backups may retain deleted bytes; not secure erasure.
        """
        check_profile(profile)
        with self._transaction() as db:
            db.execute("DELETE FROM attempts WHERE profile=?",(profile,))
            db.execute("DELETE FROM artifacts WHERE profile=?",(profile,))
