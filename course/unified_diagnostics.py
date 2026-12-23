"""Portable diagnostic routing for all outcomes, using the existing exposure ledger.

Draft only. Audio playback requires a version-pinned reviewed asset adapter.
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
import uuid

if __package__:
    from .grammar_diagnostics import TextDiagnostic, ExposureStore, RATINGS, MIN_DELAY, profile_ok, utc, stamp
    from .a0_recovery import load_bank,plan as recovery_plan
    from .a0_nontext_recovery import load_bank as load_nontext_bank
    from .grammar_diagnostic_schema import checked
    from .checkpoint_schema import read_checked
    from .remaining_diagnostic_schema import load_remaining
    from .validate import read
    from .reviewed_audio import ReviewedAudio
    from . import a0_spoken
else:
    from grammar_diagnostics import TextDiagnostic, ExposureStore, RATINGS, MIN_DELAY, profile_ok, utc, stamp
    from a0_recovery import load_bank,plan as recovery_plan
    from a0_nontext_recovery import load_bank as load_nontext_bank
    from grammar_diagnostic_schema import checked
    from checkpoint_schema import read_checked
    from remaining_diagnostic_schema import load_remaining
    from validate import read
    from reviewed_audio import ReviewedAudio
    import a0_spoken

EVIDENCE_SCHEMA = """
CREATE TABLE IF NOT EXISTS modality_observations(
 exposure_id TEXT PRIMARY KEY REFERENCES exposures(id),
 artifact_hashes TEXT NOT NULL, dimension_ratings TEXT NOT NULL,
 technical_failure INTEGER NOT NULL CHECK(technical_failure IN (0,1))
);
CREATE TABLE IF NOT EXISTS diagnostic_playbacks(
 id TEXT PRIMARY KEY, exposure_id TEXT NOT NULL REFERENCES exposures(id),
 clip_id TEXT NOT NULL, asset_sha256 TEXT NOT NULL, script_sha256 TEXT NOT NULL,
 speed REAL NOT NULL, started_at TEXT NOT NULL, completed_at TEXT,
 successful INTEGER CHECK(successful IN (0,1))
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_playback ON diagnostic_playbacks(exposure_id) WHERE completed_at IS NULL;
"""
CAPABILITIES={"speech_recording","turn_history","acoustic_or_human_review","written_response","action_response","playback_log",a0_spoken.CAPABILITY}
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
        self._recovery,self.recovery_bank_sha256=load_bank(self)
        self._nontext_recovery,self.nontext_recovery_bank_sha256,_=load_nontext_bank(self)
        self._recovery.update(self._nontext_recovery)
        self.nontext_recovery_ids=frozenset(tid for ids in self._nontext_recovery.values() for tid in ids)
    def stage_task_ids(self,outcome,stage):
        return super().stage_task_ids(outcome,stage)+self._recovery.get((outcome,stage),())
    def _add(self,t,k):
        self._tasks[t["id"]]=deepcopy(t)
        self._keys[t["id"]]={name:deepcopy(k[name]) for name in
            ("task_id","outcome_id","criterion","dimensions","status")}
        self._contexts[t["id"]]={"role":deepcopy(k.get("role")),"segments":deepcopy(k.get("segments",[]))}
    def examiner_role(self,task_id):
        """Trusted interlocutor only; no criterion, no recording transcript."""
        if task_id not in self._tasks:
            raise ValueError("Unknown task")
        return deepcopy(self._contexts.get(task_id,{}).get("role"))
    def examiner_audio_script(self,task_id):
        """Trusted evaluator only; reference text is not playback evidence."""
        if task_id not in self._tasks:
            raise ValueError("Unknown task")
        return [s["text"] for s in self._contexts.get(task_id,{}).get("segments",[])]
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

def validate_spoken_capture(raw):
    """Additional structural gate for actual captures; not an acoustic score."""
    sha=validate_recording(raw)
    with wave.open(io.BytesIO(raw),"rb") as wav:
        if wav.getnframes()<wav.getframerate()//10:
            raise ValueError("Speech capture is too short")
        data=wav.readframes(wav.getnframes())
    samples=struct.iter_unpack("<h",data)
    first=next(samples)[0]
    if not any(abs(v[0]-first)>=64 for v in samples):
        raise ValueError("Flat speech capture")
    return sha

class UnifiedExposureStore(ExposureStore):
    """Shares the existing text exposure DB, not the separate full-form store."""
    def __init__(self,path,diagnostic,*,capabilities=(),audio=None,clock=None):
        if not isinstance(diagnostic,UnifiedDiagnostic):
            raise TypeError("UnifiedDiagnostic required")
        if audio is not None and (not isinstance(audio,ReviewedAudio) or audio.manifest_hash!=diagnostic.manifest_hash or audio.root!=diagnostic.root):
            raise ValueError("Reviewed audio must match diagnostic course")
        self.audio=audio
        self.capabilities=frozenset(capabilities)
        if not self.capabilities<=CAPABILITIES:
            raise ValueError("Unknown local evidence capability")
        super().__init__(path,diagnostic,clock=clock)
        with self._connection() as db:
            db.executescript(EVIDENCE_SCHEMA)
            self._check_recovery_pin(db)
    def _recovery_pins(self):
        return {"a0_recovery_bank_sha256":self.diagnostic.recovery_bank_sha256,
                "a0_nontext_recovery_bank_sha256":self.diagnostic.nontext_recovery_bank_sha256}
    def _pin_key(self,tid):
        if tid in self.diagnostic.nontext_recovery_ids:
            return "a0_nontext_recovery_bank_sha256"
        return "a0_recovery_bank_sha256"
    def _check_recovery_pin(self,db):
        pins=self._recovery_pins()
        present={r["key"]:r["value"] for r in db.execute(
            "SELECT key,value FROM meta WHERE key IN (?,?)",tuple(pins))}
        for name,value in present.items():
            if value!=pins[name]:
                raise ValueError("Recovery bank changed after an exposure; explicit migration required")
        known={tid for ids in self.diagnostic._recovery.values() for tid in ids}
        for row in db.execute("SELECT DISTINCT task FROM exposures WHERE task LIKE 'recovery.%'"):
            if row["task"] not in known or self._pin_key(row["task"]) not in present:
                raise ValueError("Recovery exposure without its pinned bank")
    def present_a0_candidate(self,profile,outcome,stage,*,expected_task):
        """Reserve the exact fresh candidate recomputed in the write transaction.

        An untrusted client cannot choose a variant, bypass either delay,
        reopen a spent item, or attach a recovery to an exam form.
        """
        profile_ok(profile)
        with self._transaction() as db:
            self._check_practice_access(db,profile)
            self._check_form_access(db,profile,None)
            self._check_recovery_pin(db)
            if db.execute("SELECT 1 FROM exposures WHERE profile=? AND completed_at IS NULL",(profile,)).fetchone():
                raise ValueError("Finish or abandon active diagnostic")
            now=utc(self.clock())
            decision=recovery_plan(self.diagnostic,outcome,stage,self._observations(db,profile),now,MIN_DELAY)
            if not decision or decision["availability"]!="ready" or decision["task_id"]!=expected_task:
                raise ValueError("Fresh A0 diagnostic recommendation changed or is unavailable")
            task=self.diagnostic.public_task(expected_task)
            self._check_presentation(task)
            if expected_task in self.diagnostic.nontext_recovery_ids and task["clip_id"]:
                # Hash the current WAV before inserting an exposure. A missing
                # or damaged candidate must not spend the learner's reserve.
                asset=self.audio.load(task["clip_id"],task["id"])
                self._check_fresh_audio(db,profile,outcome,asset["asset_sha256"])
            if expected_task!=self.diagnostic.task_id(outcome,stage):
                pin=self._pin_key(expected_task)
                db.execute("INSERT OR IGNORE INTO meta VALUES (?,?)",
                           (pin,self._recovery_pins()[pin]))
            aid=uuid.uuid4().hex
            db.execute("INSERT INTO exposures(id,profile,outcome,stage,task,presented_at) VALUES (?,?,?,?,?,?)",
                       (aid,profile,outcome,stage,expected_task,stamp(now)))
            return {"attempt_id":aid,"task":task,"resumed":False,"fresh_within_ledger":True,
                    "mastery_status":"not_validated"}
    def _requirements(self,task,*,form=False):
        if (not form and a0_spoken.supported(task)
                and (a0_spoken.CAPABILITY in self.capabilities or task["id"] in self.diagnostic.nontext_recovery_ids)):
            return a0_spoken.requirements(task)
        return set(task["requirements"])

    def readiness(self,outcome,stage,*,form=False,task_id=None):
        base=self.diagnostic.task_id(outcome,stage)
        tid=base if task_id is None else task_id
        if tid not in self.diagnostic.stage_task_ids(outcome,stage) or (form and tid!=base):
            raise ValueError("Readiness task does not belong to diagnostic stage")
        task=self.diagnostic.public_task(tid)
        missing=set()
        if task["clip_id"]:
            if self.audio is None:
                missing.add("reviewed_audio_adapter")
            elif not self.audio.available(task["clip_id"],task["id"]):
                missing.add("reviewed_clip")
        if task["modality"]!="text":
            missing.update(self._requirements(task,form=form)-self.capabilities-{"reviewed_audio"})
        return {"ready":not missing,"missing":sorted(missing),"modality":task["modality"]}
    def _check_delayed_initial(self,db,initial,task_id,form_attempt_id):
        task=self.diagnostic.public_task(task_id)
        if form_attempt_id is None and a0_spoken.CAPABILITY in self.capabilities and task["outcome_id"].startswith("en.a0."):
            failure=db.execute("SELECT technical_failure FROM modality_observations WHERE exposure_id=?",(initial["id"],)).fetchone()
            if initial["rating"]!="demonstrated" or initial["assisted"]!=0 or (failure and failure["technical_failure"]):
                raise ValueError("A fresh independent positive initial response is required")
    def _present(self,profile,outcome,stage,*,form_attempt_id=None):
        if form_attempt_id is not None:
            self._check_presentation(self.diagnostic.public_task(self.diagnostic.task_id(outcome,stage)),form=True)
        return super()._present(profile,outcome,stage,form_attempt_id=form_attempt_id)
    def _check_presentation(self,task,*,form=False):
        if task["clip_id"]:
            if self.audio is None:
                raise ValueError("Reviewed audio adapter unavailable; no text substitution")
            if not self.audio.available(task["clip_id"],task["id"]):
                raise ValueError("Reviewed clip unavailable; no text substitution")
        if task["modality"]!="text" and not self._requirements(task,form=form)-{"reviewed_audio"}<=self.capabilities:
            raise ValueError("Required local evidence capability unavailable")
    def _active_task(self,db,profile,attempt_id):
        row=db.execute("SELECT * FROM exposures WHERE id=? AND profile=?",(attempt_id,profile)).fetchone()
        if not row or row["completed_at"] is not None:
            raise ValueError("Unknown or closed diagnostic")
        task=self.diagnostic.public_task(row["task"])
        if task["id"] not in self.diagnostic.stage_task_ids(row["outcome"],row["stage"]):
            raise ValueError("Diagnostic task identity mismatch")
        return row,task
    def _check_fresh_audio(self,db,profile,outcome,asset_sha256,*,attempt_id=None):
        # Even a partially played original can reveal the answer. A different
        # clip ID or review entry must not make identical bytes a fresh test.
        if db.execute("""SELECT 1 FROM diagnostic_playbacks p JOIN exposures e ON e.id=p.exposure_id
                         WHERE e.profile=? AND e.outcome=? AND p.asset_sha256=?
                           AND (? IS NULL OR e.id!=?) LIMIT 1""",
                      (profile,outcome,asset_sha256,attempt_id,attempt_id)).fetchone():
            raise ValueError("Reserve recording reuses audio already presented for this outcome")
    def begin_playback(self,profile,attempt_id,*,speed=1.0):
        """Return verified WAV bytes to trusted local playback adapter, not learner UI text."""
        profile_ok(profile)
        if type(speed) not in (int,float) or not 0.5<=speed<=1.5:
            raise ValueError("Invalid playback speed")
        now=utc(self.clock())
        with self._transaction() as db:
            row,task=self._active_task(db,profile,attempt_id)
            if not task["clip_id"]:
                raise ValueError("Task has no playback")
            self._check_presentation(task)
            if now<datetime.fromisoformat(row["presented_at"]):
                raise ValueError("Playback before presentation")
            if db.execute("SELECT 1 FROM diagnostic_playbacks WHERE exposure_id=? AND completed_at IS NULL",(attempt_id,)).fetchone():
                raise ValueError("Finish or interrupt active playback")
            asset=self.audio.load(task["clip_id"],task["id"])
            if task["id"] in self.diagnostic.nontext_recovery_ids:
                self._check_fresh_audio(db,profile,row["outcome"],asset["asset_sha256"],attempt_id=attempt_id)
            pid=uuid.uuid4().hex
            db.execute("INSERT INTO diagnostic_playbacks(id,exposure_id,clip_id,asset_sha256,script_sha256,speed,started_at) VALUES (?,?,?,?,?,?,?)",
                       (pid,attempt_id,task["clip_id"],asset["asset_sha256"],asset["script_sha256"],float(speed),stamp(now)))
            return {"playback_id":pid,"wav":asset["wav"],"clip_id":task["clip_id"],"speed":float(speed)}
    def finish_playback(self,profile,attempt_id,playback_id,*,completed):
        """Caller attests actual player completion; cannot prove the user heard it."""
        profile_ok(profile)
        if type(completed) is not bool:
            raise ValueError("Explicit playback completion required")
        now=utc(self.clock())
        with self._transaction() as db:
            _,task=self._active_task(db,profile,attempt_id)
            row=db.execute("SELECT * FROM diagnostic_playbacks WHERE id=? AND exposure_id=?",(playback_id,attempt_id)).fetchone()
            if not row or row["completed_at"] is not None:
                raise ValueError("Unknown or closed playback")
            if now<datetime.fromisoformat(row["started_at"]):
                raise ValueError("Playback completion before start")
            if completed:
                self._check_presentation(task)
                info=self.audio.info(task["clip_id"],task["id"])
                if (row["asset_sha256"],row["script_sha256"])!=(info["asset_sha256"],info["script_sha256"]):
                    raise ValueError("Playback asset changed")
                elapsed=(now-datetime.fromisoformat(row["started_at"])).total_seconds()
                if elapsed+0.05<info["duration_s"]/row["speed"]:
                    raise ValueError("Playback completed before expected duration")
            db.execute("UPDATE diagnostic_playbacks SET completed_at=?,successful=? WHERE id=?",
                       (stamp(now),int(completed),playback_id))
    def _playback_evidence(self,db,row,task):
        info=self.audio.info(task["clip_id"],task["id"])
        # Re-read and hash current bytes; a file changed since playback cannot be credited.
        self.audio.load(task["clip_id"],task["id"])
        events=[dict(r) for r in db.execute("SELECT * FROM diagnostic_playbacks WHERE exposure_id=? ORDER BY started_at,rowid",(row["id"],))]
        if not events or any(e["completed_at"] is None for e in events) or not any(e["successful"]==1 for e in events):
            raise ValueError("Completed playback required")
        if any((e["clip_id"],e["asset_sha256"],e["script_sha256"])!=(task["clip_id"],info["asset_sha256"],info["script_sha256"]) for e in events):
            raise ValueError("Playback does not match reviewed clip")
        assisted=len(events)!=1 or any(e["successful"]!=1 or e["speed"]!=1.0 for e in events)
        return {"reviewed_audio":info["asset_sha256"],"playback_log":digest(canonical(events).encode("utf-8"))},assisted
    def record_evidence(self,profile,attempt_id,*,artifacts,ratings,assisted,reviewer,
                        technical_failure=False):
        return self._record_evidence(profile,attempt_id,artifacts=artifacts,ratings=ratings,
            assisted=assisted,reviewer=reviewer,technical_failure=technical_failure)
    def record_text_evidence(self,profile,attempt_id,*,response,ratings,assisted,reviewer):
        """Standalone written diagnostic with the same dimension contract as forms."""
        return self._record_evidence(profile,attempt_id,artifacts={"written_response":response},
            ratings=ratings,assisted=assisted,reviewer=reviewer,allow_standalone_text=True)
    def _record_evidence(self,profile,attempt_id,*,artifacts,ratings,assisted,reviewer,
                         technical_failure=False,form_attempt_id=None,allow_standalone_text=False):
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
            self._check_form_access(db,profile,form_attempt_id,attempt_id)
            tid=row["task"]
            task=self.diagnostic.public_task(tid)
            if (tid not in self.diagnostic.stage_task_ids(row["outcome"],row["stage"])
                    or (form_attempt_id is not None and tid!=self.diagnostic.task_id(row["outcome"],row["stage"]))
                    or (task["modality"]=="text" and form_attempt_id is None and not allow_standalone_text)
                    or (allow_standalone_text and task["modality"]!="text")):
                raise ValueError("Use text observation API for text task")
            if now<datetime.fromisoformat(row["presented_at"]):
                raise ValueError("Completion before presentation")
            required=set(task["requirements"])
            if not technical_failure and self._requirements(task,form=form_attempt_id is not None)!=required:
                raise ValueError("Use scoped spoken-content observation API")
            dims=set(self.diagnostic.scorer_reference(tid)["dimensions"])
            hashes={}
            if technical_failure:
                if artifacts or ratings:
                    raise ValueError("Technical failure must not carry a grade or artifacts")
                rating="ungraded"
            else:
                self._check_presentation(task,form=form_attempt_id is not None)
                supplied=required-{"reviewed_audio","playback_log"}
                if set(artifacts)!=supplied or set(ratings)!=dims or any(not isinstance(v,str) or v not in RATINGS for v in ratings.values()):
                    raise ValueError("Complete modality evidence and dimension ratings required")
                if task["clip_id"]:
                    playback_hashes,playback_assisted=self._playback_evidence(db,row,task)
                    hashes.update(playback_hashes)
                    assisted=assisted or playback_assisted
                if "speech_recording" in required:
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
                if "action_response" in required:
                    # The two current action tasks have three displayed choices.
                    # Index is zero-based in the published stimulus/prompt order.
                    action=artifacts["action_response"]
                    if task["outcome_id"]!="en.a0.listening.02.o03" or type(action) is not int or not 0<=action<3:
                        raise ValueError("Actual displayed action selection required")
                    hashes["action_response"]=digest(canonical(action).encode("utf-8"))
                if set(hashes)!=required:
                    raise ValueError("Unsupported evidence requirement")
                values=set(ratings.values())
                rating=("ungraded" if "ungraded" in values else "not_demonstrated" if "not_demonstrated" in values
                        else "partial" if "partial" in values else "demonstrated")
            if technical_failure:
                db.execute("UPDATE diagnostic_playbacks SET completed_at=?,successful=0 WHERE exposure_id=? AND completed_at IS NULL",(stamp(now),attempt_id))
            db.execute("INSERT INTO modality_observations VALUES (?,?,?,?)",
                       (attempt_id,canonical(hashes),canonical(ratings),int(technical_failure)))
            db.execute("UPDATE exposures SET completed_at=?,rating=?,assisted=?,response_sha256=?,reviewer=? WHERE id=?",
                       (stamp(now),rating,int(assisted),digest(canonical(hashes).encode("utf-8")) if hashes else None,reviewer,attempt_id))
        return {"rating":rating,"assisted":assisted,"technical_failure":technical_failure,
                "observation_status":"ungraded" if rating=="ungraded" else "provisional_observation",
                "mastery_status":"not_validated"}
    def record_spoken_content(self,profile,attempt_id,*,turns,recordings,ratings,assisted,reviewer):
        """Trusted A0 LAN capture, not a text API or acoustic/human review.

        Hash actual individual WAVs and the immutable transcript sequence.
        Never store audio, transcript, or an invented intelligibility score.
        """
        profile_ok(profile)
        if (a0_spoken.CAPABILITY not in self.capabilities or type(assisted) is not bool
                or not nonempty(reviewer) or not reviewer.startswith(a0_spoken.POLICY+":")):
            raise ValueError("Explicit scoped spoken-content capability required")
        now=utc(self.clock())
        with self._transaction() as db:
            row,task=self._active_task(db,profile,attempt_id)
            self._check_practice_access(db,profile)
            self._check_form_access(db,profile,None,attempt_id)
            self._check_presentation(task)
            if not a0_spoken.supported(task):
                raise ValueError("Not a spoken-content task")
            if now<datetime.fromisoformat(row["presented_at"]):
                raise ValueError("Completion before presentation")
            learner=a0_spoken.validate_turns(task,turns)
            if (not isinstance(recordings,list) or len(recordings)!=len(learner)
                    or any(not isinstance(raw,bytes) for raw in recordings)
                    or sum(map(len,recordings))>MAX_ARTIFACT):
                raise ValueError("Actual individual spoken responses required")
            wav_hashes=[validate_spoken_capture(raw) for raw in recordings]
            if len(set(wav_hashes))!=len(wav_hashes):
                raise ValueError("Cannot reuse one capture for multiple turns")
            dims=set(a0_spoken.dimensions(self.diagnostic.scorer_reference(task["id"])))
            if (not isinstance(ratings,dict) or set(ratings)!=dims
                    or any(not isinstance(v,str) or v not in RATINGS for v in ratings.values())):
                raise ValueError("Complete content-only ratings required")
            hashes={"spoken_recordings":digest(canonical(wav_hashes).encode("utf-8")),
                    "spoken_turns":digest(canonical(turns).encode("utf-8")),
                    "evidence_policy":a0_spoken.POLICY}
            if task["clip_id"]:
                playback_hashes,playback_assisted=self._playback_evidence(db,row,task)
                hashes.update(playback_hashes)
                assisted=assisted or playback_assisted
            values=set(ratings.values())
            rating=("ungraded" if "ungraded" in values else "not_demonstrated" if "not_demonstrated" in values
                    else "partial" if "partial" in values else "demonstrated")
            db.execute("INSERT INTO modality_observations VALUES (?,?,?,0)",
                       (attempt_id,canonical(hashes),canonical(ratings)))
            db.execute("UPDATE exposures SET completed_at=?,rating=?,assisted=?,response_sha256=?,reviewer=? WHERE id=?",
                       (stamp(now),rating,int(assisted),digest(canonical(hashes).encode("utf-8")),reviewer,attempt_id))
        return {"rating":rating,"assisted":assisted,"technical_failure":False,
                "observation_status":"ungraded" if rating=="ungraded" else "provisional_observation",
                "mastery_status":"not_validated"}

    def resume_standalone(self,profile,attempt_id):
        """Read an open standalone exposure even if its asset is offline.

        This grants no capability to record a rating without actual evidence.
        The worker can offer a technical stop or explicit learner skip.
        """
        profile_ok(profile)
        with self._transaction() as db:
            row,task=self._active_task(db,profile,attempt_id)
            self._check_practice_access(db,profile)
            self._check_form_access(db,profile,None,attempt_id)
            return {"attempt_id":row["id"],"task":task,"resumed":True,
                    "fresh_within_ledger":False,"mastery_status":"not_validated"}
    def skip_standalone(self,profile,attempt_id,*,assisted):
        """Explicit learner skip, not a technical failure or language error.

        The exposed item remains spent. A new variant is required for a
        fresh independent observation; no raw response is fabricated.
        """
        profile_ok(profile)
        if type(assisted) is not bool:
            raise ValueError("Explicit assistance flag required")
        now=utc(self.clock())
        with self._transaction() as db:
            row,_=self._active_task(db,profile,attempt_id)
            self._check_form_access(db,profile,None,attempt_id)
            if now<datetime.fromisoformat(row["presented_at"]):
                raise ValueError("Completion before presentation")
            db.execute("UPDATE diagnostic_playbacks SET completed_at=?,successful=0 WHERE exposure_id=? AND completed_at IS NULL",(stamp(now),attempt_id))
            db.execute("INSERT INTO modality_observations VALUES (?,?,?,?)",(attempt_id,"{}","{}",0))
            db.execute("UPDATE exposures SET completed_at=?,rating='ungraded',assisted=?,reviewer='learner_skip' WHERE id=?",
                       (stamp(now),int(assisted),attempt_id))
    def interrupt_playback(self,profile,attempt_id):
        """Close a playback left active by a stopped worker before replay."""
        profile_ok(profile)
        with self._connection() as db:
            self._active_task(db,profile,attempt_id)
            event=db.execute("SELECT id FROM diagnostic_playbacks WHERE exposure_id=? AND completed_at IS NULL",(attempt_id,)).fetchone()
        if event:
            self.finish_playback(profile,attempt_id,event["id"],completed=False)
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
            rows=db.execute("SELECT e.*, m.artifact_hashes,m.dimension_ratings,m.technical_failure,f.status AS form_status FROM exposures e LEFT JOIN modality_observations m ON m.exposure_id=e.id LEFT JOIN unified_form_items i ON i.exposure_id=e.id LEFT JOIN unified_forms f ON f.id=i.form_attempt_id WHERE e.profile=? AND e.outcome=? ORDER BY e.presented_at,e.rowid",(profile,outcome))
            result=[]
            for row in rows:
                r=dict(row)
                for k in ("artifact_hashes","dimension_ratings"):
                    r[k]=json.loads(r[k]) if r[k] is not None else None
                if r.pop("form_status") in ("active","abandoned"):
                    r["rating"]="ungraded" if r["completed_at"] else None
                    for k in ("response_sha256","reviewer","assisted","artifact_hashes","dimension_ratings"):
                        r[k]=None
                result.append(r)
            return result
    def observation_snapshot(self,profile):
        """Profile-wide diagnostic snapshot without raw artifacts, hashes or reviewer notes."""
        profile_ok(profile)
        with self._connection() as db:
            return self._observations(db,profile)

    def _observations(self,db,profile):
        rows=db.execute("SELECT e.id,e.outcome,e.stage,e.task,e.presented_at,e.completed_at,e.rating,e.assisted,e.response_sha256 IS NOT NULL AS response_present,m.dimension_ratings,m.technical_failure,f.id AS form_attempt_id,f.status AS form_status FROM exposures e LEFT JOIN modality_observations m ON m.exposure_id=e.id LEFT JOIN unified_form_items i ON i.exposure_id=e.id LEFT JOIN unified_forms f ON f.id=i.form_attempt_id WHERE e.profile=? ORDER BY e.presented_at,e.rowid",(profile,))
        result=[]
        for row in rows:
            r=dict(row)
            r["dimension_ratings"]=json.loads(r["dimension_ratings"]) if r["dimension_ratings"] is not None else None
            if r["form_status"] in ("active","abandoned"):
                r["rating"]="ungraded" if r["completed_at"] else None
                r["response_present"]=False
                r["dimension_ratings"]=None
                r["assisted"]=None
            result.append(r)
        return result

    def active_form(self,profile):
        profile_ok(profile)
        with self._connection() as db:
            row=self._active_form(db,profile)
            return {"form_attempt_id":row["id"],"form_id":row["form_id"]} if row else None

    def delete_profile(self,profile):
        profile_ok(profile)
        with self._transaction() as db:
            db.execute("DELETE FROM diagnostic_playbacks WHERE exposure_id IN (SELECT id FROM exposures WHERE profile=?)",(profile,))
            db.execute("DELETE FROM modality_observations WHERE exposure_id IN (SELECT id FROM exposures WHERE profile=?)",(profile,))
            db.execute("DELETE FROM unified_form_items WHERE form_attempt_id IN (SELECT id FROM unified_forms WHERE profile=?)",(profile,))
            db.execute("DELETE FROM unified_forms WHERE profile=?",(profile,))
            db.execute("DELETE FROM exposures WHERE profile=?",(profile,))
