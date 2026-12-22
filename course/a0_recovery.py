"""Versioned supplementary diagnostic forms; no prompt generation by a model.

The catalogue is an extension, not a rewrite of the base course manifest.
It pins both banks and the exact base task/rubric contracts it extends.
"""
from datetime import datetime,timedelta
from hashlib import sha256
import json

RETRY_DELAY=timedelta(days=1)


def _sha(data):
    return sha256(data).hexdigest()


def _canonical(value):
    return json.dumps(value,ensure_ascii=False,separators=(",",":")).encode("utf-8")


def load_bank(catalog):
    root=catalog.root/"diagnostics_recovery"
    index_path=root/"index.json"
    if not index_path.exists():
        if root.exists():
            raise ValueError("Missing recovery bank index")
        return {},None
    raw=index_path.read_bytes()
    index=json.loads(raw)
    if (set(index)!={"schema_version","revision","public_sha256","private_sha256","base_catalog_sha256"}
            or index["schema_version"]!=1 or index["revision"]!="a0-recovery.v1"):
        raise ValueError("Unknown A0 recovery bank")
    def read_bank(name,hash_key,rows_key):
        data=(root/name).read_bytes()
        if _sha(data)!=index[hash_key]:
            raise ValueError("Recovery bank digest mismatch")
        value=json.loads(data)
        if (set(value)!={"schema_version","level","status",rows_key}
                or value["schema_version"]!=1 or value["level"]!="A0"
                or value["status"]!="draft" or not isinstance(value[rows_key],list)):
            raise ValueError("Invalid A0 recovery bank")
        return value[rows_key]
    tasks=read_bank("a0_v1.json","public_sha256","tasks")
    keys=read_bank("a0_v1_scoring.json","private_sha256","keys")
    by_id={k["task_id"]:k for k in keys}
    if len(by_id)!=len(keys) or len(tasks)!=len(keys):
        raise ValueError("Duplicate or unmatched recovery keys")
    result={}
    seen=set()
    contracts=[]
    additions=[]
    expected={(o["id"],stage) for o in catalog.package.outcomes()
              if o["level"]=="A0" for stage in ("initial","delayed")
              if catalog.public_task(catalog.task_id(o["id"],stage))["modality"]=="text"}
    for task in tasks:
        if set(task)!={"id","outcome_id","stage","base_task_id","domain","modality","stimulus","prompt",
                      "assistance","availability","requirements","clip_id"}:
            raise ValueError("Invalid recovery task fields")
        oid,stage,tid=task["outcome_id"],task["stage"],task["id"]
        pair=(oid,stage)
        if (pair not in expected or tid!=f"recovery.{oid}.{stage}.v1"
                or tid in seen or tid in catalog._tasks or pair in result):
            raise ValueError("Duplicate or invalid recovery identity")
        base=catalog.public_task(catalog.task_id(oid,stage))
        key=by_id[tid]
        base_key=catalog.scorer_reference(base["id"])
        if (task["base_task_id"]!=base["id"] or task["domain"]!=base["domain"]
                or task["modality"]!="text" or task["requirements"]!=["written_response"]
                or task["clip_id"] is not None or task["assistance"]!="none"
                or task["availability"]!="draft_text"
                or not isinstance(task["prompt"],str) or not task["prompt"].strip()
                or not isinstance(task["stimulus"],str)
                or set(key)!={"task_id","outcome_id","criterion","dimensions","status"}
                or key["outcome_id"]!=oid or key["dimensions"]!=base_key["dimensions"]
                or key["status"]!=base_key["status"]
                or not isinstance(key["criterion"],str) or not key["criterion"].strip()):
            raise ValueError("Recovery task changes its evidence contract")
        # No identical public stimulus+instruction to any original or other
        # reserve for the same outcome, even across stages.
        public=(task["prompt"],task["stimulus"])
        originals=[catalog.public_task(catalog.task_id(oid,s)) for s in ("initial","delayed")]
        if any(public==(t["prompt"],t["stimulus"]) for t in originals) or any(
                other["outcome_id"]==oid and public==(other["prompt"],other["stimulus"])
                for other,_ in additions):
            raise ValueError("Recovery repeats an exposed stimulus")
        contracts.append([base["id"],base["outcome_id"],base["domain"],base["modality"],
                          base["prompt"],base["stimulus"],base_key["criterion"],base_key["dimensions"]])
        seen.add(tid)
        result[pair]=(tid,)
        # Keep routing metadata out of the learner's public task contract.
        public_task={k:v for k,v in task.items() if k not in ("stage","base_task_id")}
        additions.append((public_task,key))
    if set(result)!=expected or seen!=set(by_id) or _sha(_canonical(contracts))!=index["base_catalog_sha256"]:
        raise ValueError("Incomplete or changed recovery base catalogue")
    for task,key in additions:
        catalog._add(task,key)
    return result,_sha(raw)


def candidate(row):
    """Same independent-observation contract for the ledger and read model."""
    return bool(row and row["completed_at"] and row["response_present"] and
                row["rating"]=="demonstrated" and row["assisted"]==0 and not row["technical_failure"]
                and row["form_status"] in (None,"complete"))


def valid_pair(initial,delayed,minimum_delay):
    return bool(candidate(initial) and candidate(delayed)
                and initial["id"]!=delayed["id"] and initial["task"]!=delayed["task"]
                and datetime.fromisoformat(delayed["presented_at"])>=
                    datetime.fromisoformat(initial["completed_at"])+minimum_delay)


def plan(catalog,oid,stage,observed,now,minimum_delay):
    """Trusted selection of a never-presented variant; shared with SQL reservation.

    For recovery-enabled outcomes, a delayed check must follow a positive
    current initial observation. No positive earlier delayed observation can
    be paired with a later recovered initial. The one-day cooldown prevents
    immediate answer fishing; retention still requires at least seven days.
    """
    ids=catalog.stage_task_ids(oid,stage)
    if len(ids)<2:
        return None
    own=[r for r in observed if r["outcome"]==oid]
    attempts=[r for r in own if r["stage"]==stage]
    row=attempts[-1] if attempts else None
    initial=next((r for r in reversed(own) if r["stage"]=="initial"),None)
    seen={r["task"] for r in own}
    remaining=[tid for tid in ids if tid not in seen]
    result={"availability":"closed","task_id":None,"remaining":len(remaining),"due_at":None,
            "retry":bool(attempts),"stale_delayed":False}
    if row and row["completed_at"] is None:
        return {**result,"availability":"in_progress"}
    if stage=="initial" and candidate(row):
        return result
    due=None
    if stage=="delayed":
        if not candidate(initial):
            return {**result,"availability":"needs_fresh_initial" if initial and initial["completed_at"] else "requires_initial",
                    "stale_delayed":bool(row)}
        due=datetime.fromisoformat(initial["completed_at"])+minimum_delay
        if valid_pair(initial,row,minimum_delay):
            return {**result,"due_at":due}
        if row and candidate(row):
            result["stale_delayed"]=True
    if row and row["completed_at"]:
        retry_due=datetime.fromisoformat(row["completed_at"])+RETRY_DELAY
        due=max(due,retry_due) if due else retry_due
    result.update(due_at=due)
    if not remaining:
        return {**result,"availability":"fresh_variant_exhausted"}
    result["task_id"]=remaining[0]
    result["availability"]=("retry_not_due" if row else "not_due") if due and now<due else "ready"
    return result
