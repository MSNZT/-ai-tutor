"""Trusted role and rubric reader for skill practice, not a learner-facing API.

No voice capture, grading or execution. Pass only the role to the interlocutor,
never the rubric or an answer key. The public reader does not import this module.
"""
from copy import deepcopy
import hashlib
import json
if __package__:
    from .reader import CoursePackage
    from .validate import load,read
else:
    from reader import CoursePackage
    from validate import load,read

class SkillExaminer:
    def __init__(self,root=None,*,allow_draft=False):
        self.package=CoursePackage(root,allow_draft=allow_draft)
        manifest=load(self.package.root,"manifest.json")
        self.tasks={}
        self.keys={}
        self.roles={}
        self.task_roles={}
        for entry in self.package.list_materials():
            if entry["kind"]=="skill_case":
                mid=entry["id"]
                lesson=self.package.material(mid)
                for task in self.package.list_tasks(mid):
                    self.tasks[task["id"]]=(mid,lesson["context_kind"],task)
        for e in manifest["skill_scoring"]:
            raw=read(self.package.root,e["path"]).read_bytes()
            if hashlib.sha256(raw).hexdigest()!=e["sha256"]:
                raise ValueError("Skill scorer integrity mismatch")
            data=json.loads(raw)
            self.keys.update({k["task_id"]:k for k in data["keys"]})
            self.roles.update({k["material_id"]:k for k in data["contexts"] if k["kind"]=="interlocutor_policy"})
            self.task_roles.update({k["task_id"]:k for k in data.get("task_contexts",[])})
    def role_for_task(self,task_id):
        mid,kind,task=self.tasks[task_id]
        if task["modality"]!="speech" or kind!="interlocutor_policy":
            raise ValueError("Task is not an interlocutor role")
        role=self.task_roles[task_id] if task["sequence"]==3 else self.roles[mid]
        return {"task_id":task_id,"kind":"interlocutor_policy","content":role["content"],"status":"draft"}
    def scorer_reference(self,task_id):
        return deepcopy(self.keys[task_id])
