"""Modality-aware practice on the existing scheduler and learner database.

No app/LLM/audio device imports. Reviewed assets and local capture/review are
trusted adapters. Practice evidence never certifies mastery or CEFR. Shared
case contexts are linked practice, not independent evidence.
"""
import json
import hashlib
import uuid
from copy import deepcopy
if __package__:
    from .learning import PracticeStore,check_profile,parse,iso,RATINGS,successful
    from .unified_diagnostics import CAPABILITIES,validate_recording,canonical,digest,nonempty
    from .reviewed_audio import ReviewedAudio
    from .synthesized_audio import SynthesizedPracticeAudio
    from .skill_examiner import SkillExaminer
    from .assessment_schema import DIMENSIONS
    from .validate import load,read
    from .voice_policy import MIN_CONTINUOUS_SECONDS
else:
    from learning import PracticeStore,check_profile,parse,iso,RATINGS,successful
    from unified_diagnostics import CAPABILITIES,validate_recording,canonical,digest,nonempty
    from reviewed_audio import ReviewedAudio
    from synthesized_audio import SynthesizedPracticeAudio
    from skill_examiner import SkillExaminer
    from assessment_schema import DIMENSIONS
    from validate import load,read
    from voice_policy import MIN_CONTINUOUS_SECONDS

TRANSCRIPT_DIMENSIONS={"task_fulfilment","language_control","coherence","source_fidelity","organisation","appropriateness","interaction","interaction_or_mediation","comprehension"}

SCHEMA="""
CREATE TABLE IF NOT EXISTS practice_modality_observations(
 attempt_id TEXT PRIMARY KEY REFERENCES practice_attempts(id),
 artifact_hashes TEXT NOT NULL, dimension_ratings TEXT NOT NULL,
 technical_failure INTEGER NOT NULL CHECK(technical_failure IN (0,1))
);
CREATE TABLE IF NOT EXISTS practice_playbacks(
 id TEXT PRIMARY KEY, attempt_id TEXT NOT NULL REFERENCES practice_attempts(id),
 clip_id TEXT NOT NULL, asset_sha256 TEXT NOT NULL, script_sha256 TEXT NOT NULL,
 speed REAL NOT NULL, started_at TEXT NOT NULL, completed_at TEXT,
 successful INTEGER CHECK(successful IN (0,1))
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_practice_playback ON practice_playbacks(attempt_id) WHERE completed_at IS NULL;
"""
def hash_json(value):
    return digest(canonical(value).encode("utf-8"))

class MultimodalPracticeStore(PracticeStore):
    def __init__(self,path,course,*,capabilities=(),audio=None,synthesized_audio=None,clock=None,retain_responses=False,formative_voice=False,capture_limit_seconds=None):
        if type(formative_voice) is not bool:
            raise ValueError("Explicit formative mode required")
        self.formative_voice=formative_voice
        if capture_limit_seconds is not None and (type(capture_limit_seconds) is not int or not 1<=capture_limit_seconds<=300):
            raise ValueError("Invalid capture duration limit")
        self.capture_limit_seconds=capture_limit_seconds
        self.capabilities=frozenset(capabilities)
        if not self.capabilities<=CAPABILITIES:
            raise ValueError("Unknown local evidence capability")
        if audio is not None and (not isinstance(audio,ReviewedAudio) or audio.manifest_hash!=course.manifest_hash or audio.root!=course.package.root):
            raise ValueError("Reviewed audio must match practice course")
        self.audio=audio
        if synthesized_audio is not None and (not isinstance(synthesized_audio,SynthesizedPracticeAudio) or synthesized_audio.root!=course.package.root or synthesized_audio.manifest_hash!=course.manifest_hash):
            raise ValueError("Synthesized audio must match practice course")
        self.synthesized_audio=synthesized_audio
        self.contracts={}
        self.references={}
        self.examiner=SkillExaminer(course.package.root,allow_draft=True)
        manifest=load(course.package.root,"manifest.json")
        for entry in manifest["audio_scoring"]:
            raw=read(course.package.root,entry["path"]).read_bytes()
            if hashlib.sha256(raw).hexdigest()!=entry["sha256"]:
                raise ValueError("Audio scorer integrity mismatch")
            self.references.update({k["task_id"]:k for k in json.loads(raw)["keys"]})
        for t in course.targets.values():
            if t["text_ready"]:
                continue
            lesson=course.lesson(t["id"])
            context=lesson.get("context_kind")
            for task in t["tasks"]:
                tid=task["id"]
                mode=task["modality"]
                clip=None
                source_task=None
                linked=None
                requirements=set()
                if t["kind"]=="audio_unit":
                    clip=task["clip_id"]
                    source_task=tid if clip else None
                    if mode in ("say","hear_say"):
                        requirements.update(("speech_recording","acoustic_or_human_review"))
                    if mode=="hear":
                        requirements.add("action_response" if t["outcome_id"]=="en.a0.listening.02.o03" else "written_response")
                    dims=list(DIMENSIONS[t["domain"]])
                    if t["domain"]=="phonology" and mode=="hear":
                        dims=["target_sound_recognition"]
                    if t["domain"]=="listening" and mode=="hear_say":
                        dims.append("intelligibility")
                elif t["kind"]=="skill_case":
                    key=self.examiner.scorer_reference(tid)
                    self.references[tid]=key
                    dims=list(key["rubric_dimensions"])
                    if context=="audio_script":
                        clip="clip."+t["outcome_id"]+".integrated"
                        source_task=t["tasks"][0]["id"]
                    if mode=="speech":
                        requirements.update(("speech_recording","acoustic_or_human_review"))
                        if context=="interlocutor_policy":
                            requirements.add("turn_history")
                    else:
                        requirements.add("written_response")
                    if mode=="text" and context=="interlocutor_policy":
                        linked=t["tasks"][0]["id"]
                        requirements.add("turn_history")
                    # Linked audio/writing requires replay of the actual same
                    # source. No independent-transfer claim is made.
                else:
                    raise ValueError("Unsupported practice target")
                if clip:
                    requirements.update(("reviewed_audio","playback_log"))
                self.contracts[tid]={"task_id":tid,"target":t["id"],"modality":mode,
                    "requirements":sorted(requirements),"dimensions":dims,"clip_id":clip,
                    "source_task_id":source_task,"linked_turn_task":linked}
        super().__init__(path,course,retain_responses=retain_responses,clock=clock)
        with self._connection() as db:
            db.executescript(SCHEMA)
        with self._transaction() as db:
            columns={r["name"] for r in db.execute("PRAGMA table_info(practice_playbacks)")}
            if "audio_origin" not in columns:
                db.execute("ALTER TABLE practice_playbacks ADD COLUMN audio_origin TEXT NOT NULL DEFAULT 'reviewed' CHECK(audio_origin IN ('reviewed','synthesized'))")
            if "duration_s" not in columns:
                db.execute("ALTER TABLE practice_playbacks ADD COLUMN duration_s REAL")
    def _audio_source(self,c):
        if c["clip_id"] and self.audio and self.audio.available(c["clip_id"],c["source_task_id"]):
            return "reviewed",self.audio
        if c["clip_id"] and self.synthesized_audio and self.synthesized_audio.available(c["clip_id"],c["source_task_id"]):
            return "synthesized",self.synthesized_audio
        return None,None
    def task_contract(self,task_id):
        return deepcopy(self.contracts[task_id])
    def scorer_reference(self,task_id):
        """Trusted scoring interface only, not a learner-facing response."""
        return deepcopy(self.references[task_id])
    def role_for_task(self,task_id):
        """Trusted interlocutor interface only."""
        return self.examiner.role_for_task(task_id)
    def _formative_allowed(self,c):
        return (self.formative_voice
                and "speech_recording" in c["requirements"]
                and not (set(c["requirements"])-{"speech_recording","turn_history","acoustic_or_human_review","reviewed_audio","playback_log"}))
    def _missing(self,c):
        missing=set(c["requirements"])-self.capabilities-{"reviewed_audio"}
        if self._formative_allowed(c):
            missing.discard("acoustic_or_human_review")
        if self.capture_limit_seconds is not None and MIN_CONTINUOUS_SECONDS.get(c["task_id"],0)>self.capture_limit_seconds:
            missing.add("long_speech_capture")
        if c["clip_id"] and self._audio_source(c)[1] is None:
            missing.add("reviewed_audio_adapter" if self.audio is None else "reviewed_clip")
        return sorted(missing)
    def target_ready(self,target):
        t=self.course.targets[target]
        return t["text_ready"] or all(task["id"] in self.contracts and not self._missing(self.contracts[task["id"]]) for task in t["tasks"])
    def task_readiness(self,task_id):
        missing=self._missing(self.contracts[task_id])
        return {"ready":not missing,"missing":missing}
    def _action(self,target,taught,attempts,now,*,dependency=False):
        action=super()._action(target,taught,attempts,now,dependency=dependency)
        if not self.formative_voice or action.get("purpose")!="retry_practice":
            return action
        t=self.course.targets[target]
        rows=attempts.get(target,[])
        last=next((r for r in reversed(rows) if r["completed_at"] is not None),None)
        if not last or last["notes"]!="Formative transcript only; acoustic assessment pending.":
            return action
        from datetime import timedelta
        due=parse(last["completed_at"])+timedelta(days=1)
        if now<due:
            return {"action":"review_wait","target":target,"outcome_id":t["outcome_id"],
                    "due_at":iso(due),"initial_practice_complete":False,"reason":"formative_acoustic_review_pending"}
        # Rotate only independent practice contexts; no isolated linked second case.
        candidates=t["tasks"] if t["kind"]=="audio_unit" else [t["tasks"][0]]+t["tasks"][2:]
        candidates=[k for k in candidates if k["id"] in self.contracts
                    and self._formative_allowed(self.contracts[k["id"]]) and not self._missing(self.contracts[k["id"]])
                    and not successful(next((r for r in reversed(rows) if r["task"]==k["id"]),None))]
        if not candidates:
            return action
        def last_seen(k):
            return max((r["presented_at"] for r in rows if r["task"]==k["id"]),default="")
        chosen=min(candidates,key=last_seen)
        return {**action,"task":self.course.public_task(target,chosen["id"]),
                "previously_presented":bool(last_seen(chosen)),"due_at":iso(due),
                "review_context":"formative_context_rotation"}
    def readiness(self,target):
        t=self.course.targets[target]
        return {"ready":self.target_ready(target),"tasks":[{"task_id":task["id"],"missing":self._missing(self.contracts[task["id"]])}
                for task in t["tasks"] if task["id"] in self.contracts]}
    def _active(self,db,profile,attempt_id):
        row=db.execute("SELECT * FROM practice_attempts WHERE id=? AND profile=?",(attempt_id,profile)).fetchone()
        if not row or row["completed_at"] is not None:
            raise ValueError("Unknown or closed practice")
        c=self.contracts.get(row["task"])
        if c is None:
            raise ValueError("Use text practice API")
        return row,c
    def begin_playback(self,profile,attempt_id,*,speed=1.0):
        check_profile(profile)
        if type(speed) not in (int,float) or not 0.5<=speed<=1.5:
            raise ValueError("Invalid playback speed")
        # Render outside the SQLite write lock; synthesis may be slow.
        with self._connection() as db:
            _,c=self._active(db,profile,attempt_id)
            if not c["clip_id"] or self._missing(c):
                raise ValueError("Practice playback unavailable")
            origin,adapter=self._audio_source(c)
            if db.execute("SELECT 1 FROM practice_playbacks WHERE attempt_id=? AND completed_at IS NULL",(attempt_id,)).fetchone():
                raise ValueError("Finish or interrupt active playback")
        asset=adapter.load(c["clip_id"],c["source_task_id"])
        now=self._now()
        with self._transaction() as db:
            row,current=self._active(db,profile,attempt_id)
            if current!=c or self._audio_source(c)!=(origin,adapter):
                raise ValueError("Playback contract changed")
            if now<parse(row["presented_at"]):
                raise ValueError("Playback before presentation")
            if db.execute("SELECT 1 FROM practice_playbacks WHERE attempt_id=? AND completed_at IS NULL",(attempt_id,)).fetchone():
                raise ValueError("Finish or interrupt active playback")
            if db.execute("SELECT 1 FROM practice_playbacks WHERE attempt_id=? AND audio_origin!=?",(attempt_id,origin)).fetchone():
                raise ValueError("Cannot mix synthesized and reviewed playback; restart practice")
            pid=uuid.uuid4().hex
            db.execute("INSERT INTO practice_playbacks(id,attempt_id,clip_id,asset_sha256,script_sha256,speed,started_at,audio_origin,duration_s) VALUES (?,?,?,?,?,?,?,?,?)",
                (pid,attempt_id,c["clip_id"],asset["asset_sha256"],asset["script_sha256"],float(speed),iso(now),origin,asset["duration_s"]))
            return {"playback_id":pid,"wav":asset["wav"],"clip_id":c["clip_id"],"speed":float(speed),"audio_origin":origin}
    def finish_playback(self,profile,attempt_id,playback_id,*,completed):
        check_profile(profile)
        if type(completed) is not bool:
            raise ValueError("Explicit playback completion required")
        now=self._now()
        with self._transaction() as db:
            _,c=self._active(db,profile,attempt_id)
            event=db.execute("SELECT * FROM practice_playbacks WHERE id=? AND attempt_id=?",(playback_id,attempt_id)).fetchone()
            if not event or event["completed_at"] is not None:
                raise ValueError("Unknown or closed playback")
            elapsed=(now-parse(event["started_at"])).total_seconds()
            if elapsed<0:
                raise ValueError("Playback completion before start")
            if completed:
                if self._missing(c):
                    raise ValueError("Reviewed playback unavailable")
                origin,adapter=self._audio_source(c)
                if event["audio_origin"]!=origin:
                    raise ValueError("Playback source changed")
                if origin=="synthesized":
                    if event["script_sha256"]!=adapter.script_hash(c["clip_id"],c["source_task_id"]):
                        raise ValueError("Playback recipe changed")
                    duration=event["duration_s"]
                    if duration is None or duration<=0:
                        raise ValueError("Missing synthesized playback duration")
                else:
                    info=adapter.info(c["clip_id"],c["source_task_id"])
                    if (event["asset_sha256"],event["script_sha256"])!=(info["asset_sha256"],info["script_sha256"]):
                        raise ValueError("Playback asset changed")
                    duration=info["duration_s"]
                if elapsed+0.05<duration/event["speed"]:
                    raise ValueError("Playback completed before expected duration")
            db.execute("UPDATE practice_playbacks SET completed_at=?,successful=? WHERE id=?",(iso(now),int(completed),playback_id))
    def _playback(self,db,row,c):
        origin,adapter=self._audio_source(c)
        events=[dict(r) for r in db.execute("SELECT * FROM practice_playbacks WHERE attempt_id=? ORDER BY started_at,rowid",(row["id"],))]
        if not events or any(e["completed_at"] is None for e in events) or not any(e["successful"] for e in events):
            raise ValueError("Completed playback required")
        if any(e["audio_origin"]!=origin or e["clip_id"]!=c["clip_id"] for e in events):
            raise ValueError("Playback source changed")
        if origin=="synthesized":
            recipe=adapter.script_hash(c["clip_id"],c["source_task_id"])
            if any(e["script_sha256"]!=recipe or not e["duration_s"] for e in events):
                raise ValueError("Playback does not match synthesis recipe")
            hashes={"synthesized_audio":hash_json([e["asset_sha256"] for e in events]),"playback_log":hash_json(events)}
        else:
            asset=adapter.load(c["clip_id"],c["source_task_id"])
            if any((e["asset_sha256"],e["script_sha256"])!=(asset["asset_sha256"],asset["script_sha256"]) for e in events):
                raise ValueError("Playback does not match reviewed clip")
            hashes={"reviewed_audio":asset["asset_sha256"],"playback_log":hash_json(events)}
        return hashes,len(events)!=1 or any(e["successful"]!=1 or e["speed"]!=1.0 for e in events)
    def record_evidence(self,profile,attempt_id,*,artifacts,ratings,assisted,reviewer,notes,technical_failure=False,formative_transcript=None):
        check_profile(profile)
        if type(assisted) is not bool or type(technical_failure) is not bool or not nonempty(reviewer) or not nonempty(notes) or len(notes)>20000 or not isinstance(artifacts,dict) or not isinstance(ratings,dict):
            raise ValueError("Invalid practice observation")
        now=self._now()
        with self._transaction() as db:
            row,c=self._active(db,profile,attempt_id)
            if now<parse(row["presented_at"]):
                raise ValueError("Completion before presentation")
            hashes={}
            formative=formative_transcript is not None
            if formative and (technical_failure or not self._formative_allowed(c)
                    or not nonempty(formative_transcript) or len(formative_transcript)>20000):
                raise ValueError("Unsupported formative voice observation")
            if technical_failure:
                if artifacts or ratings:
                    raise ValueError("Technical failure cannot carry a grade")
                db.execute("UPDATE practice_playbacks SET completed_at=?,successful=0 WHERE attempt_id=? AND completed_at IS NULL",(iso(now),attempt_id))
                rating="ungraded"
            else:
                required=set(c["requirements"])
                if formative:
                    required.remove("acoustic_or_human_review")
                    if any(v!="ungraded" for k,v in ratings.items() if k not in TRANSCRIPT_DIMENSIONS):
                        raise ValueError("Transcript cannot grade acoustic or modality dimensions")
                elif "acoustic_or_human_review" in required and "acoustic_or_human_review" not in self.capabilities:
                    raise ValueError("Actual acoustic or human reviewer required")
                if self._missing(c):
                    raise ValueError("Required practice capability unavailable")
                if set(artifacts)!=required-{"reviewed_audio","playback_log"} or set(ratings)!=set(c["dimensions"]) or any(not isinstance(v,str) or v not in RATINGS for v in ratings.values()):
                    raise ValueError("Complete modality evidence and dimension ratings required")
                if c["clip_id"]:
                    ph,pa=self._playback(db,row,c)
                    hashes.update(ph)
                    if "synthesized_audio" in ph:
                        required.remove("reviewed_audio")
                        required.add("synthesized_audio")
                    assisted=assisted or pa
                if "speech_recording" in required:
                    recording=validate_recording(artifacts["speech_recording"])
                    hashes["speech_recording"]=recording
                    if not formative:
                        review=artifacts["acoustic_or_human_review"]
                        if not isinstance(review,dict) or set(review)!={"recording_sha256","reviewer","notes","ratings"} or review["recording_sha256"]!=recording or review["reviewer"]!=reviewer or not nonempty(review["notes"]) or len(review["notes"])>20000 or review["ratings"]!=ratings:
                            raise ValueError("Acoustic review must match actual recording, reviewer and ratings")
                        hashes["acoustic_or_human_review"]=hash_json(review)
                if "turn_history" in required:
                    turns=artifacts["turn_history"]
                    if not isinstance(turns,list) or not 2<=len(turns)<=200 or any(not isinstance(t,dict) or set(t)!={"role","text"} or t["role"] not in ("learner","interlocutor") or not nonempty(t["text"]) or len(t["text"])>20000 for t in turns) or {t["role"] for t in turns}!={"learner","interlocutor"}:
                        raise ValueError("Actual two-sided turn history required")
                    if formative and formative_transcript!="\n".join(t["text"] for t in turns if t["role"]=="learner"):
                        raise ValueError("Formative transcript differs from learner turns")
                    hashes["turn_history"]=hash_json(turns)
                    if c["linked_turn_task"]:
                        prior=db.execute("SELECT p.*,m.artifact_hashes FROM practice_attempts p JOIN practice_modality_observations m ON m.attempt_id=p.id WHERE p.profile=? AND p.target=? AND p.task=? AND p.completed_at IS NOT NULL AND p.presented_at<=? ORDER BY p.presented_at DESC,p.rowid DESC LIMIT 1",(profile,row["target"],c["linked_turn_task"],row["presented_at"])).fetchone()
                        if not prior or not successful(prior) or json.loads(prior["artifact_hashes"]).get("turn_history")!=hashes["turn_history"]:
                            raise ValueError("Written follow-up must match previous dialogue")
                if "written_response" in required:
                    response=artifacts["written_response"]
                    if not nonempty(response) or len(response)>20000:
                        raise ValueError("Actual written response required")
                    hashes["written_response"]=digest(response.encode("utf-8"))
                if "action_response" in required:
                    action=artifacts["action_response"]
                    if type(action) is not int or not 0<=action<3:
                        raise ValueError("Actual displayed action selection required")
                    hashes["action_response"]=hash_json(action)
                if set(hashes)!=required:
                    raise ValueError("Unsupported evidence requirement")
                values=set(ratings.values())
                rating=("ungraded" if formative or "ungraded" in values else "not_demonstrated" if "not_demonstrated" in values else "partial" if "partial" in values else "demonstrated")
                if formative:
                    hashes["formative_transcript"]=digest(formative_transcript.encode("utf-8"))
            db.execute("INSERT INTO practice_modality_observations VALUES (?,?,?,?)",(attempt_id,canonical(hashes),canonical(ratings),int(technical_failure)))
            db.execute("UPDATE practice_attempts SET completed_at=?,rating=?,assisted=?,response_sha256=?,response_text=NULL,reviewer=?,notes=? WHERE id=?",
                (iso(now),rating,int(assisted),hash_json(hashes) if hashes else None,reviewer,"Formative transcript only; acoustic assessment pending." if formative else "Synthesized listening practice; not reviewed audio." if "synthesized_audio" in hashes else "Modality evidence; see dimension ratings.",attempt_id))
        return {"status":"formative_voice_observation" if formative else "formative_synthesized_audio_observation" if "synthesized_audio" in hashes else "provisional_practice_observation","rating":rating,"assisted":assisted,"mastery_status":"not_validated"}
    def abandon(self,profile,attempt_id):
        check_profile(profile)
        with self._connection() as db:
            row=db.execute("SELECT * FROM practice_attempts WHERE id=? AND profile=?",(attempt_id,profile)).fetchone()
        if not row or row["completed_at"] is not None:
            raise ValueError("Unknown or closed practice")
        if row["task"] not in self.contracts:
            return self.record(profile,attempt_id,response="",rating="ungraded",assisted=False,reviewer="abandoned",notes="No grade; practice abandoned.")
        return self.record_evidence(profile,attempt_id,artifacts={},ratings={},assisted=False,reviewer="abandoned",notes="No grade",technical_failure=True)
    def evidence_history(self,profile,target):
        check_profile(profile)
        with self._connection() as db:
            rows=db.execute("SELECT p.id,p.task,p.rating,p.assisted,m.artifact_hashes,m.dimension_ratings,m.technical_failure FROM practice_attempts p JOIN practice_modality_observations m ON m.attempt_id=p.id WHERE p.profile=? AND p.target=? ORDER BY p.presented_at,p.rowid",(profile,target))
            return [{**dict(r),"artifact_hashes":json.loads(r["artifact_hashes"]),"dimension_ratings":json.loads(r["dimension_ratings"])} for r in rows]
    def delete_profile(self,profile):
        check_profile(profile)
        with self._transaction() as db:
            db.execute("DELETE FROM practice_playbacks WHERE attempt_id IN (SELECT id FROM practice_attempts WHERE profile=?)",(profile,))
            db.execute("DELETE FROM practice_modality_observations WHERE attempt_id IN (SELECT id FROM practice_attempts WHERE profile=?)",(profile,))
            db.execute("DELETE FROM practice_attempts WHERE profile=?",(profile,))
            db.execute("DELETE FROM taught WHERE profile=?",(profile,))
