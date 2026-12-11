"""Read-only remaining diagnostic catalogue. Never serves unreviewed audio as evidence."""
from copy import deepcopy
if __package__:
    from .reader import CoursePackage
    from .validate import load,read
    from .remaining_diagnostic_schema import load_remaining
else:
    from reader import CoursePackage
    from validate import load,read
    from remaining_diagnostic_schema import load_remaining

class RemainingDiagnostic:
    def __init__(self,root=None,*,allow_draft=False):
        package=CoursePackage(root,allow_draft=allow_draft)
        manifest=load(package.root,"manifest.json")
        tasks,keys=load_remaining(package.root,manifest,{o["id"]:o for o in package.outcomes()},read)
        self._tasks={t["id"]:t for t in tasks}
        self._keys={k["task_id"]:k for k in keys}
    def tasks(self,domain=None):
        return deepcopy([t for t in self._tasks.values() if domain is None or t["domain"]==domain])
    def public_task(self,task_id):
        return deepcopy(self._tasks[task_id])
    def examiner_context(self,task_id):
        k=self._keys[task_id]
        return deepcopy({name:k[name] for name in ("role","segments")})
    def scorer_reference(self,task_id):
        k=self._keys[task_id]
        return deepcopy({name:k[name] for name in ("task_id","outcome_id","criterion","dimensions","status")})
