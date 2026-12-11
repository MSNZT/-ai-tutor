"""Portable diagnostic routing for all outcomes, using the existing exposure ledger.

Draft only. Audio playback is fail-closed until a reviewed asset adapter exists.
Speech evidence is supplied by a trusted local caller; structural checks cannot
authenticate a recording, establish acoustic competence or validate a reviewer.
No raw response or recording is stored, no automatic level or mastery update.
"""
from copy import deepcopy
from datetime import datetime
import hashlib
import io
import json
import struct
import wave

if __package__:
    from .grammar_diagnostics import TextDiagnostic, ExposureStore, RATINGS, profile_ok, utc, stamp
    from .grammar_diagnostic_schema import checked
    from .checkpoint_schema import read_checked
    from .remaining_diagnostic_schema import load_remaining
    from .validate import read
else:
    from grammar_diagnostics import TextDiagnostic, ExposureStore, RATINGS, profile_ok, utc, stamp
    from grammar_diagnostic_schema import checked
    from checkpoint_schema import read_checked
    from remaining_diagnostic_schema import load_remaining
    from validate import read

EVIDENCE_SCHEMA = """
CREATE TABLE IF NOT EXISTS modality_observations(
 exposure_id TEXT PRIMARY KEY REFERENCES exposures(id),
 artifact_hashes TEXT NOT NULL, dimension_ratings TEXT NOT NULL,
 technical_failure INTEGER NOT NULL CHECK(technical_failure IN (0,1))
);
"""
CAPABILITIES={"speech_recording","turn_history","acoustic_or_human_review","written_response"}
MAX_ARTIFACT=32*1024*1024

def nonempty(x):
    return isinstance(x,str) and bool(x.strip())

def canonical(x):
    return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False)

def digest(x):
    return hashlib.sha256(x).hexdigest()

class UnifiedDiagnostic(TextDiagnostic):
    """Same stable text IDs; additionally retains full modality contracts."""
    def __init__(self,root=None,*,allow_draft=False):
        super().__init__(root,allow_draft=allow_draft)
        self._contexts={}
        self._nontext=set()
        def add_initial(tasks,keys):
            by_id={k["task_id"]:k for k in keys}
            for t in tasks:
                oid,tid=t["outcome_id"],t["id"]
                if oid in self._blocked:
                    if t["modality"]!=self._blocked[oid] or oid in self._pairs:
                        raise ValueError("Unexpected modality pair")
                    self._pairs[oid]={"initial":tid}
                    self._nontext.add(oid)
                elif self._pairs[oid]["initial"]!=tid:
                    raise ValueError("Text diagnostic identity changed")
                self._add(t,by_id[tid])
        scorer={x["assessment_id"]:x for x in self.manifest["assessment_scoring"]}
        for e in self.manifest["assessments"]:
            se=scorer[e["id"]]
            add_initial(checked(self.root,e["path"],e["sha256"],read)["tasks"],
                        checked(self.root,se["path"],se["sha256"],read)["keys"])
        for e in self.manifest["checkpoint_banks"]:
            add_initial(read_checked(self.root,e,read)["tasks"],
                        read_checked(self.root,e,read,private=True)["keys"])
        remaining,keys=load_remaining(self.root,self.manifest,
            {o["id"]:o for o in self.package.outcomes()},read)
        by_id={k["task_id"]:k for k in keys}
        for t in remaining:
            oid,tid=t["outcome_id"],t["id"]
            self._pairs[oid]["delayed"]=tid
            self._add(t,by_id[tid])
        for pair in self._pairs.values():
            if set(pair)!={"initial","delayed"}:
                raise ValueError("Incomplete diagnostic pair")
            initial,delayed=(self._tasks[pair[s]] for s in ("initial","delayed"))
            if initial["modality"]!=delayed["modality"]:
                raise ValueError("Diagnostic modality changed")
            for t in (initial,delayed):
                # Legacy delayed text items have an implicit written contract.
                t.setdefault("requirements",["written_response"])
                t.setdefault("clip_id",None)
        self._blocked={}
    def _add(self,t,k):
        self._tasks[t["id"]]=deepcopy(t)
        self._keys[t["id"]]={name:deepcopy(k[name]) for name in
            ("task_id","outcome_id","criterion","dimensions","status")}
        self._contexts[t["id"]]={"role":deepcopy(k.get("role"))}
    def examiner_role(self,task_id):
        """Trusted interlocutor only; no criterion, no recording transcript."""
        if task_id not in self._tasks:
            raise ValueError("Unknown task")
        return deepcopy(self._contexts.get(task_id,{}).get("role"))
    def modality_coverage(self):
        counts={}
        for pair in self._pairs.values():
            mode=self._tasks[pair["initial"]]["modality"]
            counts[mode]=counts.get(mode,0)+1
        return counts

def validate_recording(raw):
    if not isinstance(raw,bytes) or not 0<len(raw)<=MAX_ARTIFACT:
        raise ValueError("Actual bounded speech WAV required")
    try:
        with wave.open(io.BytesIO(raw),"rb") as wav:
            n,rate=wav.getnframes(),wav.getframerate()
            if wav.getnchannels()!=1 or wav.getsampwidth()!=2 or wav.getcomptype()!="NONE" or not 16000<=rate<=48000 or not 0<n<=rate*300:
                raise ValueError("Expected mono PCM16 speech WAV, 16–48 kHz, at most 5 minutes")
            data=wav.readframes(n)
            if len(data)!=n*2 or max(abs(v[0]) for v in struct.iter_unpack("<h",data))<64:
                raise ValueError("Truncated or silent speech recording")
    except (wave.Error,EOFError,struct.error) as exc:
        raise ValueError("Invalid speech WAV") from exc
    return digest(raw)

class UnifiedExposureStore(ExposureStore):
    """Shares the existing text exposure DB, not the separate full-form store."""
    def __init__(self,path,diagnostic,*,capabilities=(),clock=None):
        if not isinstance(diagnostic,UnifiedDiagnostic):
            raise TypeError("UnifiedDiagnostic required")
        self.capabilities=frozenset(capabilities)
        if not self.capabilities<=CAPABILITIES:
            raise ValueError("Unknown local evidence capability")
        super().__init__(path,diagnostic,clock=clock)
        with self._connection() as db:
            db.executescript(EVIDENCE_SCHEMA)
    def readiness(self,outcome,stage):
        tid=self.diagnostic.task_id(outcome,stage)
        task=self.diagnostic.public_task(tid)
        missing=set()
        if task["clip_id"]:
            missing.add("reviewed_audio_adapter")
        if task["modality"]!="text":
            missing.update(set(task["requirements"])-self.capabilities-
                           {"reviewed_audio","playback_log","action_response"})
        return {"ready":not missing,"missing":sorted(missing),"modality":task["modality"]}
    def _check_presentation(self,task):
        if task["clip_id"]:
            raise ValueError("Reviewed audio adapter unavailable; no text substitution")
        if task["modality"]!="text" and not set(task["requirements"])<=self.capabilities:
            raise ValueError("Required local evidence capability unavailable")
    def record_evidence(self,profile,attempt_id,*,artifacts,ratings,assisted,reviewer,
                        technical_failure=False):
        """Close a non-text attempt with actual artifacts and explicit review.

        A technical failure consumes exposure without making the learner wrong.
        Only hashes and dimension labels are retained; ratings are provisional.
        The local trusted caller is responsible for consent and actual capture.
        """
        profile_ok(profile)
        if type(assisted) is not bool or type(technical_failure) is not bool or not nonempty(reviewer):
            raise ValueError("Invalid modality observation")
        if not isinstance(artifacts,dict) or not isinstance(ratings,dict):
            raise ValueError("Invalid evidence/ratings")
        now=utc(self.clock())
        with self._transaction() as db:
            row=db.execute("SELECT * FROM exposures WHERE id=? AND profile=?",(attempt_id,profile)).fetchone()
            if not row or row["completed_at"] is not None:
                raise ValueError("Unknown or closed diagnostic")
            tid=self.diagnostic.task_id(row["outcome"],row["stage"])
            task=self.diagnostic.public_task(tid)
            if tid!=row["task"] or task["modality"]=="text":
                raise ValueError("Use text observation API for text task")
            if now<datetime.fromisoformat(row["presented_at"]):
                raise ValueError("Completion before presentation")
            required=set(task["requirements"])
            dims=set(self.diagnostic.scorer_reference(tid)["dimensions"])
            hashes={}
            if technical_failure:
                if artifacts or ratings:
                    raise ValueError("Technical failure must not carry a grade or artifacts")
                rating="ungraded"
            else:
                self._check_presentation(task)
                if set(artifacts)!=required or set(ratings)!=dims or any(not isinstance(v,str) or v not in RATINGS for v in ratings.values()):
                    raise ValueError("Complete modality evidence and dimension ratings required")
                recording=validate_recording(artifacts["speech_recording"])
                hashes["speech_recording"]=recording
                review=artifacts["acoustic_or_human_review"]
                if not isinstance(review,dict) or set(review)!={"recording_sha256","reviewer","notes","ratings"} or review["recording_sha256"]!=recording or review["reviewer"]!=reviewer or not nonempty(review["notes"]) or review["ratings"]!=ratings:
                    raise ValueError("Acoustic review must match actual recording, reviewer and ratings")
                if len(review["notes"])>20000:
                    raise ValueError("Review notes too long")
                hashes["acoustic_or_human_review"]=digest(canonical(review).encode("utf-8"))
                if "turn_history" in required:
                    turns=artifacts["turn_history"]
                    if not isinstance(turns,list) or not 2<=len(turns)<=200 or any(
                        not isinstance(t,dict) or set(t)!={"role","text"} or t["role"] not in ("learner","interlocutor") or not nonempty(t["text"]) or len(t["text"])>20000 for t in turns
                    ) or {t["role"] for t in turns}!={"learner","interlocutor"}:
                        raise ValueError("Actual two-sided turn history required")
                    hashes["turn_history"]=digest(canonical(turns).encode("utf-8"))
                if "written_response" in required:
                    response=artifacts["written_response"]
                    if not nonempty(response) or len(response)>20000:
                        raise ValueError("Actual written response required")
                    hashes["written_response"]=digest(response.encode("utf-8"))
                if set(hashes)!=required:
                    raise ValueError("Unsupported evidence requirement")
                values=set(ratings.values())
                rating=("ungraded" if "ungraded" in values else "not_demonstrated" if "not_demonstrated" in values
                        else "partial" if "partial" in values else "demonstrated")
            db.execute("INSERT INTO modality_observations VALUES (?,?,?,?)",
                       (attempt_id,canonical(hashes),canonical(ratings),int(technical_failure)))
            db.execute("UPDATE exposures SET completed_at=?,rating=?,assisted=?,response_sha256=?,reviewer=? WHERE id=?",
                       (stamp(now),rating,int(assisted),digest(canonical(hashes).encode("utf-8")) if hashes else None,reviewer,attempt_id))
        return {"rating":rating,"assisted":assisted,"technical_failure":technical_failure,
                "observation_status":"ungraded" if rating=="ungraded" else "provisional_observation",
                "mastery_status":"not_validated"}
    def abandon(self,profile,attempt_id):
        profile_ok(profile)
        with self._connection() as db:
            row=db.execute("SELECT * FROM exposures WHERE id=? AND profile=?",(attempt_id,profile)).fetchone()
        if not row or row["completed_at"] is not None:
            raise ValueError("Unknown or closed diagnostic")
        if self.diagnostic.public_task(row["task"])["modality"]=="text":
            return super().abandon(profile,attempt_id)
        return self.record_evidence(profile,attempt_id,artifacts={},ratings={},assisted=False,
                                    reviewer="abandoned",technical_failure=True)
    def evidence_history(self,profile,outcome):
        profile_ok(profile)
        with self._connection() as db:
            rows=db.execute("SELECT e.*, m.artifact_hashes,m.dimension_ratings,m.technical_failure FROM exposures e LEFT JOIN modality_observations m ON m.exposure_id=e.id WHERE e.profile=? AND e.outcome=? ORDER BY e.presented_at,e.rowid",(profile,outcome))
            result=[]
            for row in rows:
                r=dict(row)
                for k in ("artifact_hashes","dimension_ratings"):
                    r[k]=json.loads(r[k]) if r[k] is not None else None
                result.append(r)
            return result
    def delete_profile(self,profile):
        profile_ok(profile)
        with self._transaction() as db:
            db.execute("DELETE FROM modality_observations WHERE exposure_id IN (SELECT id FROM exposures WHERE profile=?)",(profile,))
            db.execute("DELETE FROM exposures WHERE profile=?",(profile,))
