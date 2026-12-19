"""Pack optional structured tutoring context before the existing DeepSeek adapter.

The pinned voice adapter counts UTF-8 bytes conservatively, including its
JSON schema suffix, rather than actual tokenizer tokens. Keep this estimate
in lockstep with the adapter; offline replay tests use its real _messages.
Never trim the current utterance, instructions, task facts, rubric, schema,
system prompt or active clarification/practice. No extra inference calls.
"""
import json

class ContextBudgetExceeded(ValueError):
    retryable=False
    def __init__(self,estimate,limit):
        self.estimate=estimate
        self.limit=limit
        super().__init__("Structured request exceeds local context budget")

def compact_json(value):
    return json.dumps(value,ensure_ascii=False,separators=(",",":"),allow_nan=False)

def estimate_structured(system,user,schema):
    expanded=system+"\nReturn only a JSON object, without Markdown."
    if schema is not None:
        expanded+="\nJSON schema: "+compact_json(schema)
    sizes=[len(x.encode("utf-8")) for x in (expanded,user)]
    return max(32+sum(16+(n+2)//3 for n in sizes),
               (128+sum(64+n for n in sizes)+3)//4)

def pack_structured(system,user,schema,limit):
    """Return user payload and numeric metadata. Only optional tutor fields
    are removable. Keep recent turns as complete records, newest first in
    priority, and maintain original order in the retained suffix.
    """
    before=estimate_structured(system,user,schema)
    target=max(0,limit-128)
    meta={"before":before,"after":before,"limit":limit,"dropped_history":0,
          "dropped_completed":0,"dropped_prior_learning":False}
    if before<=target:
        return user,meta
    try:
        payload=json.loads(user)
    except (ValueError,TypeError,RecursionError):
        payload=None
    # Explicit ownership: only our tutor/support payloads have these fields.
    # Do NOT trim assessed dialogue transcripts, grading rubrics, or arbitrary
    # JSON that happens to contain a list.
    tutor=(isinstance(payload,dict) and isinstance(payload.get("recent_dialogue"),list)
           and "kind" in payload and "instruction" in payload and "goal" in payload
           and ("learner" in payload and "alternative_may_complete" in payload
                or "question" in payload and "replay_available" in payload))
    if not tutor:
        if before>limit:raise ContextBudgetExceeded(before,limit)
        return user,meta
    history=list(payload["recent_dialogue"])
    completed=payload.get("recent_completed")
    if not isinstance(completed,list):completed=None
    def render():
        value=compact_json(payload)
        meta["after"]=estimate_structured(system,value,schema)
        return value
    value=render()
    if meta["after"]>target and payload.get("personal_facts"):
        payload["personal_facts"]=[]
        meta["dropped_personal_facts"]=True
        value=render()
    # Keep at least the last two records while dropping stale lesson turns.
    while meta["after"]>target and len(history)>2:
        history.pop(0)
        payload["recent_dialogue"]=history
        meta["dropped_history"]+=1
        value=render()
    # Completed IDs are weaker context than the last learner/tutor exchange.
    if meta["after"]>target and completed:
        payload["recent_completed"]=[]
        meta["dropped_completed"]=len(completed)
        value=render()
    if meta["after"]>target and payload.get("prior_learning"):
        payload["prior_learning"]={}
        meta["dropped_prior_learning"]=True
        value=render()
    while meta["after"]>target and history:
        history.pop(0)
        payload["recent_dialogue"]=history
        meta["dropped_history"]+=1
        value=render()
    # A rare large indispensable payload may need the safety margin. Never
    # cut it further or silently switch model; fail locally if still too large.
    if meta["after"]>limit:
        raise ContextBudgetExceeded(meta["after"],limit)
    return value,meta
