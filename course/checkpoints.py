"""Read-only draft checkpoint bank. Separate learner prompts and trusted scorer data.

Does not grade, promote or record mastery. Local API separation is not security.
"""
from pathlib import Path
from copy import deepcopy
if __package__:
    from .validate import validate,load,read
    from .checkpoint_schema import read_checked
else:
    from validate import validate,load,read
    from checkpoint_schema import read_checked
ROOT=Path(__file__).resolve().parent

class CheckpointPackage:
    def __init__(self,root=ROOT,*,allow_draft=False):
        self.root=Path(root).resolve()
        if not allow_draft:
            raise ValueError("Draft checkpoints require explicit opt-in")
        errors,_=validate(self.root)
        if errors:
            raise ValueError("Invalid course: "+"; ".join(errors))
        self.manifest=load(self.root,"manifest.json")
        self.index={e["level"]:e for e in self.manifest["checkpoint_banks"]}
    def tasks(self,level=None,domain=None):
        rows=[]
        for l,e in self.index.items():
            if level is not None and level!=l:
                continue
            rows.extend(t for t in read_checked(self.root,e,read)["tasks"] if domain is None or t["domain"]==domain)
        return deepcopy(rows)
    def task(self,task_id):
        for task in self.tasks():
            if task["id"]==task_id:
                return task
        raise KeyError(task_id)
    def for_outcome(self,outcome_id):
        matches=[t for t in self.tasks() if t["outcome_id"]==outcome_id]
        return matches[0] if matches else None
    def examiner_context(self,task_id):
        """Trusted examiner only: separate role and recording script, not criteria."""
        key=self._key(task_id)
        return {k:deepcopy(key[k]) for k in ("role","segments")}
    def scorer_reference(self,task_id):
        """Trusted scorer only; never supply to learner or interlocutor."""
        key=self._key(task_id)
        return {k:deepcopy(key[k]) for k in ("task_id","outcome_id","criterion","dimensions","status")}
    def _key(self,task_id):
        task=self.task(task_id)
        level=task["outcome_id"].split(".")[1].upper()
        keys=read_checked(self.root,self.index[level],read,private=True)["keys"]
        return next(k for k in keys if k["task_id"]==task_id)
