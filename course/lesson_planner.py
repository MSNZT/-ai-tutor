"""Authored lesson planner: bounded, explicit teaching sequence, no target rotation.

Guided exposure is NOT independent practice, pronunciation scoring or mastery.
The route is versioned independently of the course data and progress is pinned
to the exact route bytes. New clients use this planner, not the exercise bank.
"""
from pathlib import Path
from datetime import datetime,timezone
import hashlib
import json
import re
import unicodedata

def normalize(text):
    text=unicodedata.normalize("NFKC",text).casefold().replace("’","'")
    return " ".join(re.sub(r"[^\w\s']"," ",text).split())

_ONES=("zero","one","two","three","four","five","six","seven","eight","nine","ten",
       "eleven","twelve","thirteen","fourteen","fifteen","sixteen","seventeen","eighteen","nineteen")
_TENS=("","","twenty","thirty","forty","fifty","sixty","seventy","eighty","ninety")

def cardinal_words(n):
    if type(n) is not int or not 0<=n<=100:
        raise ValueError("Unsupported cardinal")
    if n<20:
        return _ONES[n]
    if n==100:
        return "one hundred"
    return _TENS[n//10]+(" "+_ONES[n%10] if n%10 else "")

def spoken_normalize(text):
    """Cardinal digits may be an ASR rendering of actual speech.

    Not a writing/dictation rule; no correction toward an expected answer.
    """
    def cardinal(word):
        return cardinal_words(int(word)) if re.fullmatch(r"0|[1-9][0-9]?|100",word) else word
    return " ".join(cardinal(word) for word in normalize(text).split())

_UNAMBIGUOUS_CONTRACTIONS={
    "i'm":"i am","you're":"you are","we're":"we are","they're":"they are",
    "isn't":"is not","aren't":"are not",
}
def spoken_equivalent(text):
    """Only deterministic grammatical equivalences, not fuzzy ASR matching."""
    return " ".join(_UNAMBIGUOUS_CONTRACTIONS.get(word,word) for word in spoken_normalize(text).split())

def written_normalize(text):
    """Preserve spelling, punctuation and case; only normalize whitespace."""
    return " ".join(unicodedata.normalize("NFC",text).split())

def known_number_phrase(text,known):
    value=normalize(text)
    for n in range(101):
        if cardinal_words(n)==value:
            parts=value.split() if 20<n<100 else [value]
            return all(part in known or "number "+part in known for part in parts)
    return False

def elementary_audio(text):
    words=normalize(text).split()
    if not words:
        return False
    if all(re.fullmatch(r"[a-z]",w) for w in words):
        return True
    if len(words)==1 and words[0] in (*_ONES,*_TENS[2:]):
        return True
    if len(words)==2 and ((words[0] in _TENS[2:] and words[1] in _ONES[1:10]) or words==["one","hundred"]):
        return True
    return False

def input_mode(step):
    kind=step["kind"]
    if kind=="study":
        return "acknowledgement"
    if kind in ("listen_choice","read_choice","write","dictation"):
        return "written"
    return "speech"

def route_registry(course):
    """Registry is a contiguous authored prefix per level, not a promotion rule."""
    root=course.package.root/"authoring"/"lessons"
    index=json.loads((root/"index.json").read_bytes())
    if set(index)!={"schema_version","routes"} or index["schema_version"] not in (1,2,3) or not isinstance(index["routes"],list):
        raise ValueError("Invalid guided route registry")
    fields={"route_id","level","phase","path"}
    if index["schema_version"]>=2:
        fields.add("requires")
    routes=[]
    for row in index["routes"]:
        permitted=fields|({"extension"} if index["schema_version"]==3 else set())
        if not isinstance(row,dict) or not fields<=set(row)<=permitted or not all(isinstance(row[k],str) and row[k] for k in ("route_id","level","phase","path")) or Path(row["path"]).name!=row["path"]:
            raise ValueError("Invalid guided route entry")
        if "extension" in row and (not isinstance(row["extension"],str) or not row["extension"] or Path(row["extension"]).name!=row["extension"] or row["extension"]==row["path"]):
            raise ValueError("Invalid guided route extension")
        course.phase_outcomes(row["level"],row["phase"])
        routes.append({**row,"requires":row.get("requires")})
    by_phase={(r["level"],r["phase"]):r for r in routes}
    if len(by_phase)!=len(routes) or len({r["route_id"] for r in routes})!=len(routes):
        raise ValueError("Duplicate guided route")
    for row in routes:
        phases=[p["id"] for p in course.trajectory[row["level"]]]
        i=phases.index(row["phase"])
        previous=by_phase.get((row["level"],phases[i-1])) if i else None
        if (i and previous is None) or row["requires"]!=(previous["route_id"] if previous else None):
            raise ValueError("Guided route prerequisite must be the preceding authored phase")
    return by_phase

class LessonPlan:
    def __init__(self,course,level="A0",phase="a0.phase.01"):
        self.course=course
        root=course.package.root/"authoring"/"lessons"
        course.phase_outcomes(level,phase)
        registry=route_registry(course)
        entry=registry.get((level,phase))
        if entry is None:
            raise ValueError("No authored guided route for this level/phase")
        phases=course.trajectory[level]
        i=next(i for i,p in enumerate(phases) if p["id"]==phase)
        self.previous=LessonPlan(course,level,phases[i-1]["id"]) if i else None
        self.next_phase=phases[i+1] if i+1<len(phases) and (level,phases[i+1]["id"]) in registry else None
        raw=(root/entry["path"]).read_bytes()
        # Preserve the original first-route hash. A later route is pinned to
        # its entire prerequisite chain, not only its own JSON.
        self.digest=hashlib.sha256(self.previous.digest.encode("ascii")+b"\\0"+raw if self.previous else raw).hexdigest()
        self.data=json.loads(raw)
        if set(self.data)!={"schema_version","route_id","level","phase","status","lessons"} or self.data["schema_version"] not in (1,2,3) or self.data["status"]!="draft":
            raise ValueError("Invalid guided lesson route")
        self.route_id=self.data["route_id"]
        self.level=self.data["level"]
        self.phase=self.data["phase"]
        if (self.route_id,self.level,self.phase)!=(entry["route_id"],level,phase):
            raise ValueError("Guided route identity mismatch")
        scope=course.phase_outcomes(self.level,self.phase)
        self.lessons=list(self.data["lessons"])
        self.base_digest=self.digest
        self.base_step_ids={s["id"] for l in self.lessons for s in l["steps"]}
        base_lesson_count=len(self.lessons)
        if "extension" in entry:
            extension_raw=(root/entry["extension"]).read_bytes()
            extension=json.loads(extension_raw)
            if extension.get("schema_version")==4:
                if __package__:
                    from .guided_templates import compile_extension
                else:
                    from guided_templates import compile_extension
                extension=compile_extension(course,extension)
                # The expanded lesson bytes also pin the compiler/material
                # output. Changes require an explicit progress migration.
                extension_raw+=b"\\0"+json.dumps(extension,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode("utf-8")
            if set(extension)!={"schema_version","route_id","level","phase","status","lessons"} or extension["schema_version"]!=3 or extension["status"]!="draft" or (extension["route_id"],extension["level"],extension["phase"])!=(self.route_id,level,phase) or not extension["lessons"]:
                raise ValueError("Invalid guided route extension")
            self.lessons.extend(extension["lessons"])
            self.digest=hashlib.sha256(self.base_digest.encode("ascii")+b"\\0"+extension_raw).hexdigest()
        self.steps={}
        known=set(self.previous.known) if self.previous else set()
        prefixes=set(self.previous.prefixes) if self.previous else set()
        known_letters=set(self.previous.known_letters) if self.previous else set()
        self.prior_models=list(self.previous.models) if self.previous else []
        self.models=list(self.prior_models)
        lesson_ids=set()
        for lesson_index,lesson in enumerate(self.lessons):
            schema=self.data["schema_version"] if lesson_index<base_lesson_count else 3
            if set(lesson)!={"id","title","intro","goal","outcomes","steps"} or lesson["id"] in lesson_ids or not lesson["steps"] or not set(lesson["outcomes"])<=scope:
                raise ValueError("Invalid guided lesson")
            lesson_ids.add(lesson["id"])
            if not all(isinstance(lesson[k],str) and lesson[k].strip() for k in ("title","intro","goal")):
                raise ValueError("Missing lesson introduction")
            for step in lesson["steps"]:
                if schema==3 and step.get("kind")=="number":
                    if set(step)!={"id","kind","instruction","cue","accept","value"} or not isinstance(step["id"],str) or not step["id"].startswith(lesson["id"]+".") or step["id"] in self.steps or not isinstance(step["instruction"],str) or not step["instruction"].strip() or step["cue"]:
                        raise ValueError("Invalid guided number step")
                    number=cardinal_words(step["value"])
                    if step["accept"]!=[number,"number "+number]:
                        raise ValueError("Invalid cardinal response")
                    parts=number.split() if 20<step["value"]<100 else [number]
                    if any(part not in known and "number "+part not in known for part in parts):
                        raise ValueError("Number composition before modeled components")
                    self.steps[step["id"]]=(lesson,step)
                    continue
                if schema==3 and step.get("kind")=="conversation":
                    if __package__:
                        from .guided_conversation import validate_step
                    else:
                        from guided_conversation import validate_step
                    validate_step(course,self.level,lesson,step,known,normalize)
                    if step["id"] in self.steps:
                        raise ValueError("Duplicate guided step")
                    self.steps[step["id"]]=(lesson,step)
                    continue
                if schema==3 and step.get("kind") in ("study","listen_choice","read_choice","write","dictation"):
                    self.validate_board_step(step,lesson,known,known_letters)
                    if step["id"] in self.steps:
                        raise ValueError("Duplicate guided step")
                    self.steps[step["id"]]=(lesson,step)
                    continue
                fields={"id","kind","accept","instruction","cue"}
                if schema>=2 and step.get("kind")=="personal":
                    fields.add("example")
                if schema>=2 and "strict_form" in step:
                    fields.add("strict_form")
                    if type(step["strict_form"]) is not bool or step.get("kind") not in ("recall","respond"):
                        raise ValueError("Invalid guided strict form flag")
                if schema>=2 and "reply" in step:
                    fields.add("reply")
                    if step.get("kind")=="model" or not isinstance(step["reply"],str) or not step["reply"].strip():
                        raise ValueError("Invalid authored dialogue reply")
                if set(step)!=fields or step["id"] in self.steps or not step["id"].startswith(lesson["id"]+"."):
                    raise ValueError("Invalid guided step")
                kind=step["kind"]
                accept=step["accept"]
                if kind not in ("model","recall","respond","personal") or not accept or any(not isinstance(a,str) or not a or normalize(a)!=a for a in accept):
                    raise ValueError("Invalid guided response contract")
                if not isinstance(step["instruction"],str) or not step["instruction"].strip() or not isinstance(step["cue"],str):
                    raise ValueError("Missing guided instruction")
                if kind=="model":
                    if len(accept)!=1 or normalize(step["cue"])!=accept[0]:
                        raise ValueError("Model must explicitly present its response")
                    known.add(accept[0])
                    self.models.append(step)
                    # A personal response is allowed only after a modeled
                    # example containing that exact prefix plus a name.
                    for prefix in ("i am","i'm","my name is"):
                        if accept[0].startswith(prefix+" "):
                            prefixes.add(prefix)
                elif kind=="personal":
                    if not set(accept)<=prefixes:
                        raise ValueError("Personal response before modeled example")
                    if schema>=2:
                        example=step["example"]
                        if not isinstance(example,str) or example not in known or not any(example.startswith(prefix+" ") for prefix in accept):
                            raise ValueError("Personal step must reference a complete previously modeled example")
                elif not set(accept)<=known:
                    raise ValueError("Unintroduced expression in retrieval")
                if kind=="respond" and not step["cue"]:
                    raise ValueError("Missing dialogue cue")
                if kind=="recall" and step["cue"]:
                    raise ValueError("Recall must not reveal the answer")
                # New A0 routes also bound the tutor's language. Familiar
                # answers alone are insufficient if the question is unknown.
                if self.level=="A0" and schema>=2:
                    if kind in ("respond","personal") and step["cue"] and normalize(step["cue"]) not in known:
                        raise ValueError("Unintroduced dialogue cue")
                    if step.get("reply") and normalize(step["reply"]) not in known:
                        raise ValueError("Unintroduced dialogue reply")
                self.steps[step["id"]]=(lesson,step)
        if not self.steps:
            raise ValueError("Empty guided lesson route")
        self.known=frozenset(known)
        self.prefixes=frozenset(prefixes)
        self.known_letters=frozenset(known_letters)

    @staticmethod
    def validate_board_step(step,lesson,known,known_letters):
        kind=step["kind"]
        fields={"id","kind","instruction","cue","stimulus","accept","hint"}
        if kind in ("listen_choice","read_choice"):
            fields.add("options")
        if set(step)!=fields or not isinstance(step["id"],str) or not step["id"].startswith(lesson["id"]+"."):
            raise ValueError("Invalid guided board step")
        if not all(isinstance(step[k],str) for k in ("instruction","cue","stimulus","hint")) or not step["instruction"].strip() or not step["hint"].strip():
            raise ValueError("Missing guided board instruction")
        accept=step["accept"]
        if not isinstance(accept,list) or not accept or any(not isinstance(a,str) or not a.strip() or a!=written_normalize(a) for a in accept) or len(set(accept))!=len(accept):
            raise ValueError("Invalid written response contract")
        if kind in ("listen_choice","dictation"):
            if not step["cue"].strip() or step["stimulus"]:
                raise ValueError("Audio-only task must hide its stimulus")
        elif not step["stimulus"].strip() or (kind!="study" and step["cue"]):
            raise ValueError("Written task must use a visible stimulus")
        if kind=="study" and step["cue"]:
            letters=normalize(step["cue"]).split()
            if letters and all(re.fullmatch(r"[a-z]",letter) for letter in letters):
                known_letters.update(letters)
            elif not known_number_phrase(step["cue"],known):
                raise ValueError("Study audio must use an elementary modeled sequence")
        if kind=="study" and accept!=["continue"]:
            raise ValueError("Study only records explicit acknowledgement")
        if kind in ("listen_choice","read_choice"):
            options=step["options"]
            if not isinstance(options,list) or not 2<=len(options)<=5 or any(not isinstance(o,str) or not o.strip() or o!=written_normalize(o) for o in options) or len(set(options))!=len(options) or len(accept)!=1 or not set(accept)<=set(options):
                raise ValueError("Invalid guided choice contract")
        if kind in ("listen_choice","dictation"):
            cue=normalize(step["cue"])
            letters=cue.split()
            spelling=bool(letters) and all(letter in known_letters for letter in letters)
            if cue not in known and not spelling and not known_number_phrase(cue,known):
                raise ValueError("Unintroduced guided audio cue")

    def personal_example(self,step):
        models=list(self.prior_models)
        for _,previous in self.steps.values():
            if previous["id"]==step["id"]:
                break
            if previous["kind"]=="model":
                models.append(previous)
        for model in reversed(models):
            if step.get("example") is not None:
                if model["accept"][0]==step["example"]:
                    return model["cue"]
            elif any(model["accept"][0].startswith(prefix+" ") for prefix in step["accept"]):
                return model["cue"]
        raise ValueError("Missing previously taught personal example")
    def matches(self,step,text):
        if step["kind"]=="conversation":
            return False
        if step["kind"] in ("study","listen_choice","read_choice","write","dictation"):
            return written_normalize(text) in step["accept"]
        if step["kind"]=="personal":
            value=normalize(text)
            # Accept a name slot, never claim a name is acoustically correct.
            for prefix in step["accept"]:
                if value.startswith(prefix+" "):
                    tail=value[len(prefix)+1:].split()
                    if not tail or tail[0] in _ONES or tail[0] in _TENS[2:] or tail[0] in {"hundred","here","there","tired","cold"}:
                        return False
                    if len(tail)>1 and tail[0] in {"not","a","an","from","in","at"}:
                        return False
                    return 1<=len(tail)<=4 and all(re.fullmatch(r"[a-z]+(?:[-'][a-z]+)*",word) for word in tail)
            return False
        canonical=spoken_normalize if step["kind"]=="model" or step.get("strict_form",False) else spoken_equivalent
        return canonical(text) in {canonical(answer) for answer in step["accept"]}

SCHEMA="""
CREATE TABLE IF NOT EXISTS guided_lesson_steps(
 profile TEXT NOT NULL, route_id TEXT NOT NULL, route_hash TEXT NOT NULL,
 step_id TEXT NOT NULL, observed_at TEXT NOT NULL,
 PRIMARY KEY(profile,route_id,step_id)
);
CREATE TABLE IF NOT EXISTS guided_deferred_steps(
 profile TEXT NOT NULL, route_id TEXT NOT NULL, route_hash TEXT NOT NULL,
 step_id TEXT NOT NULL, deferred_at TEXT NOT NULL,
 PRIMARY KEY(profile,route_id,step_id)
);
CREATE TABLE IF NOT EXISTS guided_step_observations(
 profile TEXT NOT NULL, route_id TEXT NOT NULL, route_hash TEXT NOT NULL,
 step_id TEXT NOT NULL, observed_at TEXT NOT NULL,
 source TEXT NOT NULL CHECK(source IN ('speech','written','acknowledgement')),
 observation TEXT NOT NULL CHECK(observation IN ('transcript_match','written_match','acknowledged','rubric_task_fulfilled')),
 assisted INTEGER NOT NULL CHECK(assisted IN (0,1)),
 transcript_reviewed INTEGER CHECK(transcript_reviewed IN (0,1)),
 PRIMARY KEY(profile,route_id,step_id)
);
"""

class LessonPlanner:
    def __init__(self,store,profile,*,level="A0",phase="a0.phase.01"):
        if not isinstance(profile,str) or not profile.strip() or len(profile)>128:
            raise ValueError("Invalid guided learner profile")
        self.store=store
        self.profile=profile
        self.plan=LessonPlan(store.course,level,phase)
        with store._connection() as db:
            db.executescript(SCHEMA)
        self.completed()  # reject incompatible saved route rather than resetting it
    @staticmethod
    def _can_defer_kind(step):
        # Never bypass a teaching/model step. A later lesson must still
        # wait for ALL steps of the current lesson.
        return step["kind"] in {"recall","respond","personal","number",
                                "listen_choice","read_choice","write","dictation","conversation"}

    def _route_state(self,db,plan):
        rows=list(db.execute("""
            SELECT step_id,route_hash,'done' AS state FROM guided_lesson_steps
            WHERE profile=? AND route_id=?
            UNION ALL
            SELECT step_id,route_hash,'deferred' AS state FROM guided_deferred_steps
            WHERE profile=? AND route_id=?
            """,(self.profile,plan.route_id,self.profile,plan.route_id)))
        if any(r["step_id"] not in plan.steps or (r["route_hash"]!=plan.digest and not (r["route_hash"]==plan.base_digest and r["step_id"] in plan.base_step_ids)) for r in rows):
            raise ValueError("Guided route changed; explicit migration required")
        done={r["step_id"] for r in rows if r["state"]=="done"}
        deferred={r["step_id"] for r in rows if r["state"]=="deferred"}
        if done & deferred:
            raise ValueError("Completed step cannot remain deferred")
        if any(not self._can_defer_kind(plan.steps[sid][1]) for sid in deferred):
            raise ValueError("Teaching step cannot be deferred")
        covered=done|deferred
        order=list(plan.steps)
        if covered!=set(order[:len(covered)]):
            raise ValueError("Guided lesson history is not a contiguous prefix")
        # Only the first unfinished lesson may contain deferred work;
        # no work in a subsequent lesson may precede its completion.
        unfinished=False
        for lesson in plan.lessons:
            ids={step["id"] for step in lesson["steps"]}
            if unfinished and ids & covered:
                raise ValueError("Progress crossed an unfinished lesson")
            if not ids<=done:
                unfinished=True
        return done,deferred

    def _completed_for(self,db,plan):
        return self._route_state(db,plan)[0]

    def _state(self,db):
        previous=self.plan.previous
        while previous is not None:
            if len(self._completed_for(db,previous))!=len(previous.steps):
                raise ValueError("Guided prerequisite route is incomplete")
            previous=previous.previous
        return self._route_state(db,self.plan)

    def _completed(self,db):
        return self._state(db)[0]

    def completed(self):
        with self.store._connection() as db:
            db.execute("BEGIN")
            return self._completed(db)

    def deferred(self):
        with self.store._connection() as db:
            db.execute("BEGIN")
            return self._state(db)[1]

    def _next(self,done,deferred):
        for lesson in self.plan.lessons:
            pending=[s for s in lesson["steps"] if s["id"] not in done]
            if not pending:
                continue
            fresh=[s for s in pending if s["id"] not in deferred]
            step=fresh[0] if fresh else pending[0]
            return {"action":"guided_step","lesson":lesson,"step":step,
                    "lesson_completed_steps":len(lesson["steps"])-len(pending),
                    "lesson_total_steps":len(lesson["steps"]),
                    "completed_steps":len(done),"total_steps":len(self.plan.steps),
                    "deferred_steps":len(deferred),"revisiting_deferred":step["id"] in deferred,
                    "can_defer":len(fresh)>1 and self._can_defer_kind(step)}
        return {"action":"guided_route_complete","completed_steps":len(done),"total_steps":len(self.plan.steps),
                "next_phase":self.plan.next_phase["id"] if self.plan.next_phase else None,
                "next_phase_title":self.plan.next_phase["title"] if self.plan.next_phase else None,
                "deferred_steps":0}

    def next(self):
        with self.store._connection() as db:
            db.execute("BEGIN")
            return self._next(*self._state(db))

    def _pending_step(self,db,step_id):
        action=self._next(*self._state(db))
        if action["action"]!="guided_step" or action["step"]["id"]!=step_id:
            raise ValueError("Guided step is not the next pending step")
        return action["step"]

    def defer(self,step_id):
        """Postpone eligible practice to the end of the SAME lesson.

        Explicit action only. Deferred work is not completion, and cannot
        be postponed again once the lesson reaches its recovery queue.
        """
        with self.store._transaction() as db:
            action=self._next(*self._state(db))
            if action["action"]!="guided_step" or action["step"]["id"]!=step_id:
                raise ValueError("Guided step is not the next pending step")
            if not action["can_defer"]:
                return False
            digest=self.plan.base_digest if step_id in self.plan.base_step_ids else self.plan.digest
            db.execute("INSERT INTO guided_deferred_steps VALUES (?,?,?,?,?)",
                       (self.profile,self.plan.route_id,digest,step_id,self.store._now().isoformat()))
            return True

    def _record_step(self,db,step_id,*,source,observation,assisted,transcript_reviewed=None):
        now=self.store._now().isoformat()
        digest=self.plan.base_digest if step_id in self.plan.base_step_ids else self.plan.digest
        db.execute("INSERT INTO guided_lesson_steps VALUES (?,?,?,?,?)",
                   (self.profile,self.plan.route_id,digest,step_id,now))
        db.execute("DELETE FROM guided_deferred_steps WHERE profile=? AND route_id=? AND step_id=?",
                   (self.profile,self.plan.route_id,step_id))
        db.execute("INSERT INTO guided_step_observations VALUES (?,?,?,?,?,?,?,?,?)",
                   (self.profile,self.plan.route_id,digest,step_id,now,source,observation,
                    int(assisted),None if transcript_reviewed is None else int(transcript_reviewed)))

    @staticmethod
    def _observation_flags(source,assisted,transcript_reviewed):
        if type(assisted) is not bool or transcript_reviewed is not None and type(transcript_reviewed) is not bool:
            raise ValueError("Explicit observation flags required")
        if source!="speech" and transcript_reviewed is not None:
            raise ValueError("Transcript review applies only to speech")

    def observe(self,step_id,*,transcript,confirmed,source="speech",assisted=False,transcript_reviewed=None):
        # Caller must obtain actual confirmed input in the requested modality.
        # A usable transcript is not necessarily a human-reviewed transcript.
        self._observation_flags(source,assisted,transcript_reviewed)
        if type(confirmed) is not bool or not confirmed or not isinstance(transcript,str) or not transcript.strip() or len(transcript)>1000:
            return False
        with self.store._transaction() as db:
            step=self._pending_step(db,step_id)
            if source!=input_mode(step) or not self.plan.matches(step,transcript):
                return False
            observation={"speech":"transcript_match","written":"written_match","acknowledgement":"acknowledged"}[source]
            self._record_step(db,step_id,source=source,observation=observation,assisted=assisted,
                              transcript_reviewed=transcript_reviewed)
        return True

    def observe_conversation(self,step_id,*,turns,evaluate,assisted=False,transcript_reviewed=None):
        # The provider is not allowed to select a route, step, or DB write.
        # Grade outside the write transaction; check the same pending step
        # again before accepting its formative observation.
        self._observation_flags("speech",assisted,transcript_reviewed)
        if __package__:
            from .guided_conversation import grade_conversation
        else:
            from guided_conversation import grade_conversation
        with self.store._connection() as db:
            db.execute("BEGIN")
            step=self._pending_step(db,step_id)
        if step["kind"]!="conversation":
            raise ValueError("Expected a guided conversation step")
        result=grade_conversation(self.store,step,turns,evaluate,level=self.plan.level)
        if result["accepted"]:
            with self.store._transaction() as db:
                self._pending_step(db,step_id)
                self._record_step(db,step_id,source="speech",observation="rubric_task_fulfilled",
                                  assisted=assisted,transcript_reviewed=transcript_reviewed)
        return result

    def _observations(self,db,done):
        rows=[dict(r) for r in db.execute(
            "SELECT step_id,route_hash,observed_at,source,observation,assisted,transcript_reviewed "
            "FROM guided_step_observations WHERE profile=? AND route_id=? ORDER BY observed_at,rowid",
            (self.profile,self.plan.route_id))]
        for row in rows:
            sid=row["step_id"]
            expected=self.plan.base_digest if sid in self.plan.base_step_ids else self.plan.digest
            if sid not in done or row["route_hash"]!=expected:
                raise ValueError("Invalid guided observation linkage")
            step=self.plan.steps[sid][1]
            source=input_mode(step)
            observation=("rubric_task_fulfilled" if step["kind"]=="conversation" else
                         {"speech":"transcript_match","written":"written_match","acknowledgement":"acknowledged"}[source])
            if row["source"]!=source or row["observation"]!=observation:
                raise ValueError("Invalid guided observation modality")
            if source!="speech" and row["transcript_reviewed"] is not None:
                raise ValueError("Unexpected transcript review")
        return rows

    def observations(self):
        """Read only typed formative observations, never infer missing history."""
        with self.store._connection() as db:
            db.execute("BEGIN")
            done,_=self._state(db)
            return self._observations(db,done)

    def progress_snapshot(self):
        with self.store._connection() as db:
            db.execute("BEGIN")
            done,deferred=self._state(db)
            observations=self._observations(db,done)
            return {"route_id":self.plan.route_id,"level":self.plan.level,"phase":self.plan.phase,
                    "completed_steps":len(done),"total_steps":len(self.plan.steps),
                    "deferred_steps":len(deferred),
                    "typed_observations":len(observations),
                    "legacy_completion_without_observation":len(done)-len(observations),
                    "assisted_observations":sum(r["assisted"] for r in observations),
                    "human_reviewed_transcripts":sum(r["transcript_reviewed"]==1 for r in observations),
                    "acoustic_evidence":0,"mastery_status":"not_validated"}


def select_guided_phase(store,profile,level="A0"):
    """Resume the first unfinished authored phase, never infer level mastery.

    If the authored prefix is complete, return its last phase so the client
    can show a completed-route summary rather than launch a random exercise.
    """
    course=store.course
    registry=route_registry(course)
    if level not in course.trajectory:
        raise ValueError("Unknown level")
    last=None
    for phase in course.trajectory[level]:
        pid=phase["id"]
        if (level,pid) not in registry:
            break
        planner=LessonPlanner(store,profile,level=level,phase=pid)
        last=pid
        if planner.next()["action"]!="guided_route_complete":
            return pid
    if last is None:
        raise ValueError("No authored guided route for this level")
    return last
