"""Independent diagnostic interface and conservative observation protocol.

No LLM, learner storage or level promotion. Trusted callers must supply actual
artifact evidence, exposure history, and reviewer attestations. This module
checks the protocol, not the truth of caller-supplied observations.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
if __package__:
    from .validate import validate,read,load
else:
    from validate import validate,read,load

ROOT=Path(__file__).resolve().parent
RATINGS={"demonstrated","partial","not_demonstrated","ungraded"}
HEX=set("0123456789abcdef")
def nonempty(x):
    return isinstance(x,str) and bool(x.strip())
def sha(x):
    return isinstance(x,str) and len(x)==64 and set(x)<=HEX

class AssessmentPackage:
    def __init__(self,root=ROOT,*,allow_draft=False):
        self.root=Path(root).resolve()
        errors,_=validate(self.root)
        if errors:
            raise ValueError("Invalid course: "+"; ".join(errors))
        if not allow_draft:
            raise ValueError("Draft diagnostics require explicit opt-in")
        self.manifest=load(self.root,"manifest.json")
        self.forms={e["id"]:e for e in self.manifest["assessments"]}
        self.keys={e["assessment_id"]:e for e in self.manifest["assessment_scoring"]}
    def _checked(self,entry):
        raw=read(self.root,entry["path"]).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=entry["sha256"]:
            raise ValueError("Assessment artifact changed")
        return json.loads(raw)
    def catalog(self,level=None):
        result=[]
        for aid,e in self.forms.items():
            f=self._checked(e)
            if level is None or level==f["level"]:
                result.append({k:f[k] for k in ("id","level","variant","revision","review_status","calibration_status")})
        return result
    def public_form(self,aid):
        f=self._checked(self.forms[aid])
        return {k:deepcopy(f[k]) for k in ("id","revision","level","variant","instructions","tasks","calibration_status")}
    def begin(self,aid,*,previously_exposed):
        if type(previously_exposed) is not bool:
            raise ValueError("Explicit exposure status required")
        form=self.public_form(aid)
        return {"assessment_id":aid,"revision":form["revision"],"form_sha256":self.forms[aid]["sha256"],"scorer_sha256":self.keys[aid]["sha256"],"course_version":self.manifest["version"],"previously_exposed":previously_exposed,"submitted":[]}
    def _session_form(self,session):
        aid=session["assessment_id"]
        form=self.public_form(aid)
        if session["revision"]!=form["revision"] or session["form_sha256"]!=self.forms[aid]["sha256"] or session["scorer_sha256"]!=self.keys[aid]["sha256"] or session["course_version"]!=self.manifest["version"]:
            raise ValueError("Session pinned to different assessment revision")
        expected=[t["id"] for t in form["tasks"]][:len(session["submitted"])]
        if [r["task_id"] for r in session["submitted"]]!=expected:
            raise ValueError("Invalid session sequence")
        return form
    def next_task(self,session):
        form=self._session_form(session)
        n=len(session["submitted"])
        return deepcopy(form["tasks"][n]) if n<len(form["tasks"]) else None
    def submit(self,session,observation):
        """Store only a protocol record; no score or answer disclosure."""
        task=self.next_task(session)
        if task is None or observation.get("task_id")!=task["id"]:
            raise ValueError("Only current task may be submitted once")
        fields={"task_id","artifacts","assistance_used","technical_failure","elapsed_seconds","ratings","reviewer","evidence_notes"}
        if set(observation)!=fields or type(observation["assistance_used"]) is not bool or type(observation["technical_failure"]) is not bool:
            raise ValueError("Invalid observation fields")
        elapsed=observation["elapsed_seconds"]
        if type(elapsed) not in (int,float) or not 0<=elapsed<=86400:
            raise ValueError("Invalid elapsed time")
        if not isinstance(observation["artifacts"],dict) or not isinstance(observation["ratings"],dict):
            raise ValueError("Invalid evidence/ratings")
        if any(k not in task["requirements"] or not sha(v) for k,v in observation["artifacts"].items()):
            raise ValueError("Artifact references must be SHA-256 values for required evidence")
        if any(not isinstance(v,str) or v not in RATINGS for v in observation["ratings"].values()):
            raise ValueError("Invalid rating")
        updated=deepcopy(session)
        updated["submitted"].append(deepcopy(observation))
        return updated
    def examiner_role(self,session):
        """Trusted examiner only: private interlocutor role, never grading criterion."""
        task=self.next_task(session)
        if task is None or task["modality"] not in ("dialogue","dialogue_write"):
            return None
        keys=self._checked(self.keys[session["assessment_id"]])["keys"]
        return next(k["role"] for k in keys if k["task_id"]==task["id"])
    def diagnostic_report(self,session):
        form=self._session_form(session)
        if len(session["submitted"]) != len(form["tasks"]):
            raise ValueError("Diagnostic ratings are withheld until the form is complete")
        keys={k["task_id"]:k for k in self._checked(self.keys[session["assessment_id"]])["keys"]}
        by_id={r["task_id"]:r for r in session["submitted"]}
        items=[]
        for task in form["tasks"]:
            tid=task["id"]
            r=by_id.get(tid)
            reasons=[]
            if r is None:
                reasons.append("not_attempted")
            else:
                if session["previously_exposed"]:
                    reasons.append("previous_exposure")
                if r["assistance_used"]:
                    reasons.append("assisted")
                if r["technical_failure"]:
                    reasons.append("technical_failure")
                if set(r["artifacts"])!=set(task["requirements"]):
                    reasons.append("missing_required_evidence")
                if task["clip_id"]:
                    # Draft.9 has no verified audio assets. An asserted hash cannot bypass this.
                    reasons.append("reviewed_audio_unavailable")
                if set(r["ratings"])!=set(keys[tid]["dimensions"]) or not nonempty(r["reviewer"]) or not nonempty(r["evidence_notes"]):
                    reasons.append("incomplete_review")
            items.append({"task_id":tid,"domain":task["domain"],"outcome_id":task["outcome_id"],
                          "observation_status":"ungraded" if reasons else "provisional_observation",
                          "ratings":{} if reasons else deepcopy(r["ratings"]),"reasons":reasons})
        return {"assessment_id":form["id"],"level_tested":form["level"],"completed":len(session["submitted"])==len(form["tasks"]),
                "items":items,"level_awarded":None,"mastery_updates":[],"calibration_status":"not_calibrated",
                "warning":"Draft diagnostic observations only; caller evidence and reviewer claims not independently verified. Not CEFR certification."}
