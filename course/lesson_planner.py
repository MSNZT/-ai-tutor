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

def spoken_normalize(text):
    """Cardinal digits may be an ASR rendering of actual speech.

    Not a writing/dictation rule; no correction toward an expected answer.
    """
    def cardinal(word):
        if not re.fullmatch(r"0|[1-9][0-9]?|100",word):
            return word
        n=int(word)
        if n<20:
            return _ONES[n]
        if n==100:
            return "one hundred"
        return _TENS[n//10]+(" "+_ONES[n%10] if n%10 else "")
    return " ".join(cardinal(word) for word in normalize(text).split())

_UNAMBIGUOUS_CONTRACTIONS={
    "i'm":"i am","you're":"you are","we're":"we are","they're":"they are",
    "isn't":"is not","aren't":"are not",
}
def spoken_equivalent(text):
    """Only deterministic grammatical equivalences, not fuzzy ASR matching."""
    return " ".join(_UNAMBIGUOUS_CONTRACTIONS.get(word,word) for word in spoken_normalize(text).split())

def route_registry(course):
    """Registry is a contiguous authored prefix per level, not a promotion rule."""
    root=course.package.root/"authoring"/"lessons"
    index=json.loads((root/"index.json").read_bytes())
    if set(index)!={"schema_version","routes"} or index["schema_version"] not in (1,2) or not isinstance(index["routes"],list):
        raise ValueError("Invalid guided route registry")
    fields={"route_id","level","phase","path"}
    if index["schema_version"]==2:
        fields.add("requires")
    routes=[]
    for row in index["routes"]:
        if not isinstance(row,dict) or set(row)!=fields or not all(isinstance(row[k],str) and row[k] for k in ("route_id","level","phase","path")) or Path(row["path"]).name!=row["path"]:
            raise ValueError("Invalid guided route entry")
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
        if set(self.data)!={"schema_version","route_id","level","phase","status","lessons"} or self.data["schema_version"] not in (1,2) or self.data["status"]!="draft":
            raise ValueError("Invalid guided lesson route")
        self.route_id=self.data["route_id"]
        self.level=self.data["level"]
        self.phase=self.data["phase"]
        if (self.route_id,self.level,self.phase)!=(entry["route_id"],level,phase):
            raise ValueError("Guided route identity mismatch")
        scope=course.phase_outcomes(self.level,self.phase)
        self.lessons=self.data["lessons"]
        self.steps={}
        known=set(self.previous.known) if self.previous else set()
        prefixes=set(self.previous.prefixes) if self.previous else set()
        self.prior_models=list(self.previous.models) if self.previous else []
        self.models=list(self.prior_models)
        lesson_ids=set()
        for lesson in self.lessons:
            if set(lesson)!={"id","title","intro","goal","outcomes","steps"} or lesson["id"] in lesson_ids or not lesson["steps"] or not set(lesson["outcomes"])<=scope:
                raise ValueError("Invalid guided lesson")
            lesson_ids.add(lesson["id"])
            if not all(isinstance(lesson[k],str) and lesson[k].strip() for k in ("title","intro","goal")):
                raise ValueError("Missing lesson introduction")
            for step in lesson["steps"]:
                fields={"id","kind","accept","instruction","cue"}
                if self.data["schema_version"]==2 and step.get("kind")=="personal":
                    fields.add("example")
                if self.data["schema_version"]==2 and "strict_form" in step:
                    fields.add("strict_form")
                    if type(step["strict_form"]) is not bool or step.get("kind") not in ("recall","respond"):
                        raise ValueError("Invalid guided strict form flag")
                if self.data["schema_version"]==2 and "reply" in step:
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
                    if self.data["schema_version"]==2:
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
                if self.level=="A0" and self.data["schema_version"]==2:
                    if kind in ("respond","personal") and step["cue"] and normalize(step["cue"]) not in known:
                        raise ValueError("Unintroduced dialogue cue")
                    if step.get("reply") and normalize(step["reply"]) not in known:
                        raise ValueError("Unintroduced dialogue reply")
                self.steps[step["id"]]=(lesson,step)
        if not self.steps:
            raise ValueError("Empty guided lesson route")
        self.known=frozenset(known)
        self.prefixes=frozenset(prefixes)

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
    def _completed_for(self,db,plan):
        rows=list(db.execute("SELECT step_id,route_hash FROM guided_lesson_steps WHERE profile=? AND route_id=?",(self.profile,plan.route_id)))
        if any(r["route_hash"]!=plan.digest or r["step_id"] not in plan.steps for r in rows):
            raise ValueError("Guided route changed; explicit migration required")
        done={r["step_id"] for r in rows}
        order=list(plan.steps)
        if done!=set(order[:len(done)]):
            raise ValueError("Guided lesson history is not a contiguous prefix")
        return done
    def _completed(self,db):
        previous=self.plan.previous
        while previous is not None:
            if len(self._completed_for(db,previous))!=len(previous.steps):
                raise ValueError("Guided prerequisite route is incomplete")
            previous=previous.previous
        return self._completed_for(db,self.plan)
    def completed(self):
        with self.store._connection() as db:
            return self._completed(db)
    def next(self):
        done=self.completed()
        for lesson in self.plan.lessons:
            pending=[s for s in lesson["steps"] if s["id"] not in done]
            if pending:
                return {"action":"guided_step","lesson":lesson,"step":pending[0],
                        "lesson_completed_steps":len(lesson["steps"])-len(pending),
                        "lesson_total_steps":len(lesson["steps"]),
                        "completed_steps":len(done),"total_steps":len(self.plan.steps)}
        return {"action":"guided_route_complete","completed_steps":len(done),"total_steps":len(self.plan.steps),
                "next_phase":self.plan.next_phase["id"] if self.plan.next_phase else None,
                "next_phase_title":self.plan.next_phase["title"] if self.plan.next_phase else None}
    def observe(self,step_id,*,transcript,confirmed):
        # Caller must have obtained actual confirmed speech; the deterministic
        # comparison checks only the transcript, not acoustic correctness.
        if type(confirmed) is not bool or not confirmed or not isinstance(transcript,str) or not transcript.strip() or len(transcript)>1000:
            return False
        with self.store._transaction() as db:
            done=self._completed(db)
            pending=next((sid for sid in self.plan.steps if sid not in done),None)
            if pending!=step_id:
                raise ValueError("Guided step is not the next pending step")
            _,step=self.plan.steps[step_id]
            if not self.plan.matches(step,transcript):
                return False
            now=self.store._now().isoformat()
            db.execute("INSERT INTO guided_lesson_steps VALUES (?,?,?,?,?)",
                       (self.profile,self.plan.route_id,self.plan.digest,step_id,now))
        return True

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
