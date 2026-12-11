"""App-side provider selection for the independent course pilot.

A cloud selection is explicit. Never switch silently after a failure, never
upload audio or profile history. The caller chooses a retry or the backup.
Provider instances are reused, so switching does not reset session spend.
"""
from dataclasses import replace

class CourseProvider:
    def __init__(self,config,factory,*,selected="deepseek",local_model="gemma-12b-q4",
                 deepseek_model="deepseek-flash",budget="1.00",cloud_allowed=False):
        if type(cloud_allowed) is not bool:
            raise ValueError("Explicit cloud permission required")
        self.config=config
        self.factory=factory
        self.local_model=local_model
        self.deepseek_model=deepseek_model
        self.budget=budget
        self.cloud_allowed=cloud_allowed
        self.instances={}
        self.select(selected)
    def select(self,name):
        if name not in ("deepseek","local"):
            raise ValueError("Unknown provider")
        if name=="deepseek" and not self.cloud_allowed:
            raise ValueError("Cloud grading requires explicit permission")
        self.selected=name
    @property
    def reviewer(self):
        return "deepseek:"+self.deepseek_model if self.selected=="deepseek" else "local:"+self.local_model
    def _provider(self):
        name=self.selected
        if name not in self.instances:
            conf=replace(self.config,provider=name,model=self.local_model,
                         deepseek_model=self.deepseek_model,deepseek_budget_usd=self.budget)
            self.instances[name]=self.factory(conf)
            # voice-first branch supports one bounded retry for transient
            # structured failures; main's older provider remains single-shot.
            instance=self.instances[name]
            if name=="deepseek" and hasattr(instance,"structured_retries"):
                instance.structured_retries=1
        return self.instances[name]
    def evaluate(self,system,user,schema):
        return self._provider().extract_structured(system,user,schema)
    def usage(self):
        p=self.instances.get("deepseek")
        return p.usage_snapshot() if p is not None and hasattr(p,"usage_snapshot") else None
