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

class LessonPlan:
    def __init__(self,course,level="A0",phase="a0.phase.01"):
        self.course=course
        root=course.package.root/"authoring"/"lessons"
        course.phase_outcomes(level,phase)
        index=json.loads((root/"index.json").read_bytes())
        if set(index)!={"schema_version","routes"} or index["schema_version"]!=1:
            raise ValueError("Invalid guided route registry")
        routes=index["routes"]
        if any(set(r)!={"route_id","level","phase","path"} or Path(r["path"]).name!=r["path"] for r in routes):
            raise ValueError("Invalid guided route entry")
        if len({(r["level"],r["phase"]) for r in routes})!=len(routes) or len({r["route_id"] for r in routes})!=len(routes):
            raise ValueError("Duplicate guided route")
        matches=[r for r in routes if (r["level"],r["phase"])==(level,phase)]
        if len(matches)!=1:
            raise ValueError("No authored guided route for this level/phase")
        entry=matches[0]
        raw=(root/entry["path"]).read_bytes()
        self.digest=hashlib.sha256(raw).hexdigest()
        self.data=json.loads(raw)
        if set(self.data)!={"schema_version","route_id","level","phase","status","lessons"} or self.data["schema_version"]!=1 or self.data["status"]!="draft":
            raise ValueError("Invalid guided lesson route")
        self.route_id=self.data["route_id"]
        self.level=self.data["level"]
        self.phase=self.data["phase"]
        if (self.route_id,self.level,self.phase)!=(entry["route_id"],level,phase):
            raise ValueError("Guided route identity mismatch")
        scope=course.phase_outcomes(self.level,self.phase)
        self.lessons=self.data["lessons"]
        self.steps={}
        known=set()
        prefixes=set()
        lesson_ids=set()
        for lesson in self.lessons:
            if set(lesson)!={"id","title","intro","goal","outcomes","steps"} or lesson["id"] in lesson_ids or not lesson["steps"] or not set(lesson["outcomes"])<=scope:
                raise ValueError("Invalid guided lesson")
            lesson_ids.add(lesson["id"])
            if not all(isinstance(lesson[k],str) and lesson[k].strip() for k in ("title","intro","goal")):
                raise ValueError("Missing lesson introduction")
            for step in lesson["steps"]:
                if set(step)!={"id","kind","accept","instruction","cue"} or step["id"] in self.steps or not step["id"].startswith(lesson["id"]+"."):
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
                    # A personal response is allowed only after a modeled
                    # example containing that exact prefix plus a name.
                    for prefix in ("i am","i'm","my name is"):
                        if accept[0].startswith(prefix+" "):
                            prefixes.add(prefix)
                elif kind=="personal":
                    if not set(accept)<=prefixes:
                        raise ValueError("Personal response before modeled example")
                elif not set(accept)<=known:
                    raise ValueError("Unintroduced expression in retrieval")
                if kind=="respond" and not step["cue"]:
                    raise ValueError("Missing dialogue cue")
                if kind=="recall" and step["cue"]:
                    raise ValueError("Recall must not reveal the answer")
                self.steps[step["id"]]=(lesson,step)
        if not self.steps:
            raise ValueError("Empty guided lesson route")
    def matches(self,step,text):
        value=normalize(text)
        if step["kind"]=="personal":
            # Accept a name slot, never claim a name is acoustically correct.
            for prefix in step["accept"]:
                if value.startswith(prefix+" "):
                    tail=value[len(prefix)+1:].split()
                    return 1<=len(tail)<=4 and all(re.fullmatch(r"[a-z]+(?:[-'][a-z]+)*",word) for word in tail)
            return False
        return value in step["accept"]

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
    def _completed(self,db):
        rows=list(db.execute("SELECT step_id,route_hash FROM guided_lesson_steps WHERE profile=? AND route_id=?",(self.profile,self.plan.route_id)))
        if any(r["route_hash"]!=self.plan.digest or r["step_id"] not in self.plan.steps for r in rows):
            raise ValueError("Guided route changed; explicit migration required")
        done={r["step_id"] for r in rows}
        order=list(self.plan.steps)
        if done!=set(order[:len(done)]):
            raise ValueError("Guided lesson history is not a contiguous prefix")
        return done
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
        return {"action":"guided_route_complete","completed_steps":len(done),"total_steps":len(self.plan.steps)}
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
