"""Explicit provider selection and bounded, same-provider request retries."""
from dataclasses import replace
import json
import math
import os
import re
import shlex
from threading import Lock
from time import sleep
if __package__:
    from .provider_context import pack_structured
else:
    from provider_context import pack_structured

MAX_PROVIDER_REQUEST_CHARS=65536
MAX_PROVIDER_RESPONSE_CHARS=30000


def read_deepseek_key(path):
    inherited=os.environ.get("DEEPSEEK_API_KEY","").strip()
    if inherited:
        return inherited
    try:
        with path.open(encoding="utf-8-sig") as file:
            for line in file:
                match=re.match(r"^\s*(?:export\s+)?DEEPSEEK_API_KEY\s*=\s*(.*)$",line)
                if match is None:
                    continue
                try:
                    parts=shlex.split(match[1],comments=True)
                except ValueError:
                    return None
                if len(parts)==1 and re.fullmatch(r"[A-Za-z0-9._-]+",parts[0]):
                    return parts[0]
                return None
    except (OSError,UnicodeError):
        pass
    return None

class ClosedDiagnosticProvider:
    """No transport or credentials; a mistaken model call fails closed."""
    reviewer="local:closed-a0"
    def request_counts(self):
        return {"local":0,"deepseek":0}
    def usage(self):
        return None
    def evaluate(self,*args,**kwargs):
        raise RuntimeError("Closed diagnostic cannot invoke a model")


class CourseProvider:
    def __init__(self,config,factory,*,selected="deepseek",local_model="gemma-12b-q4",
                 deepseek_model="deepseek-flash",budget="1.00",cloud_allowed=False,wait_before_retry=sleep):
        if type(cloud_allowed) is not bool:
            raise ValueError("Explicit cloud permission required")
        self.config=config
        self.factory=factory
        self.local_model=local_model
        self.deepseek_model=deepseek_model
        self.budget=budget
        self.cloud_allowed=cloud_allowed
        self.wait_before_retry=wait_before_retry
        self.instances={}
        self.transport_attempts={"local":0,"deepseek":0}
        self._request_lock=Lock()
        self.select(selected)
    def select(self,name):
        if name not in ("deepseek","local"):
            raise ValueError("Unknown provider")
        if name=="deepseek" and not self.cloud_allowed:
            raise ValueError("Cloud grading requires explicit permission")
        with self._request_lock:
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
            # One retry policy owns the total number of physical requests,
            # including when the installed transport has its own retry loop.
            instance=self.instances[name]
            if name=="deepseek" and hasattr(instance,"structured_retries"):
                instance.structured_retries=0
        return self.instances[name]
    def request_counts(self):
        return dict(self.transport_attempts)
    def evaluate(self,system,user,schema,*,retry=True):
        if not isinstance(system,str) or not isinstance(user,str) or not isinstance(schema,dict):
            raise ValueError("Invalid structured provider request")
        if len(system)+len(user)>MAX_PROVIDER_REQUEST_CHARS:
            raise ValueError("Provider context too large")
        schema_text=json.dumps(schema,ensure_ascii=False,allow_nan=False)
        if len(system)+len(user)+len(schema_text)>MAX_PROVIDER_REQUEST_CHARS:
            raise ValueError("Provider context too large")
        secret=getattr(self.config,"deepseek_api_key",None)
        if isinstance(secret,str) and len(secret)>=16 and any(secret in part for part in (system,user,schema_text)):
            raise ValueError("Credential is not permitted in model context")
        if not self._request_lock.acquire(blocking=False):
            raise RuntimeError("A provider request is already active")
        try:
            return self._evaluate_locked(system,user,schema,retry=retry,secret=secret)
        finally:
            self._request_lock.release()

    def _prepared_context(self,user,metadata):
        """Opt-in synthetic beta trace hook; production stores no prompt."""
        pass

    def _evaluate_locked(self,system,user,schema,*,retry,secret):
        name=self.selected
        provider=self._provider()
        limit=getattr(getattr(provider,"config",self.config),"context_tokens",None)
        if name=="deepseek" and type(limit) is int and limit>0:
            user,metadata=pack_structured(system,user,schema,limit)
            self._prepared_context(user,metadata)
        def request():
            self.transport_attempts[name]+=1
            raw=provider.extract_structured(system,user,schema)
            if isinstance(raw,str):
                if len(raw)>MAX_PROVIDER_RESPONSE_CHARS:
                    raise ValueError("Provider response too large")
                if isinstance(secret,str) and len(secret)>=16 and secret in raw:
                    raise ValueError("Credential is not permitted in model output")
            return raw
        delays=(.4,.8) if name=="deepseek" and retry else ()
        for delay in delays:
            try:
                return request()
            except Exception as exc:
                retryable=getattr(exc,"retryable",isinstance(exc,(TimeoutError,ConnectionError)))
                if retryable is not True:
                    raise
                retry_after=getattr(exc,"retry_after",None)
                if retry_after is not None:
                    if not isinstance(retry_after,(int,float)) or not math.isfinite(retry_after) or retry_after>3:
                        raise
                    delay=max(delay,retry_after)
                self.wait_before_retry(delay)
        return request()
    def usage(self):
        p=self.instances.get("deepseek")
        return p.usage_snapshot() if p is not None and hasattr(p,"usage_snapshot") else None
