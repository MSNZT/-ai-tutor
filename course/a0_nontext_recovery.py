"""Append-only non-text A0 reserves, with independently pinned private recipes.

Legacy text recovery bytes and pin remain unchanged. No reserve can replace
an original task, expose a key, or transfer an approved WAV to another task.
"""
from pathlib import Path
from copy import deepcopy
from hashlib import sha256
import json

if __package__:
    from .a0_reserve_recipes import BY_TASK, fingerprint
    from .a0_spoken import OUTCOMES
else:
    from a0_reserve_recipes import BY_TASK, fingerprint
    from a0_spoken import OUTCOMES


def _sha(data):
    return sha256(data).hexdigest()


def _canonical(value):
    return json.dumps(value,ensure_ascii=False,separators=(",",":")).encode("utf-8")


def _nonempty(x):
    return isinstance(x,str) and bool(x.strip())


def read_bank(root):
    folder=Path(root)/"diagnostics_recovery"
    path=folder/"nontext_index.json"
    if not path.exists():
        if any((folder/name).exists() for name in ("a0_nontext_v1.json","a0_nontext_v1_scoring.json")):
            raise ValueError("Missing non-text recovery index")
        return [],[],None,None
    raw=path.read_bytes()
    index=json.loads(raw)
    if (set(index)!={"schema_version","revision","public_sha256","private_sha256","base_catalog_sha256","recipe_sha256"}
            or index["schema_version"]!=1 or index["revision"]!="a0-nontext-recovery.v1"
            or index["recipe_sha256"]!=fingerprint()):
        raise ValueError("Non-text recovery index or recipe changed")
    def load(name,hash_key,rows_key):
        data=(folder/name).read_bytes()
        if _sha(data)!=index[hash_key]:
            raise ValueError("Non-text recovery bank digest mismatch")
        value=json.loads(data)
        if (set(value)!={"schema_version","level","status",rows_key}
                or value["schema_version"]!=1 or value["level"]!="A0" or value["status"]!="draft"
                or not isinstance(value[rows_key],list)):
            raise ValueError("Invalid non-text recovery bank schema")
        return value[rows_key]
    return load("a0_nontext_v1.json","public_sha256","tasks"),load("a0_nontext_v1_scoring.json","private_sha256","keys"),index,_sha(raw)


def load_bank(catalog):
    tasks,keys,index,index_sha=read_bank(catalog.root)
    if index is None:
        return {},None,[]
    by_id={k["task_id"]:k for k in keys}
    if len(by_id)!=len(keys) or len(tasks)!=len(keys):
        raise ValueError("Unmatched or duplicate non-text recovery keys")
    expected={(o["id"],stage) for o in catalog.package.outcomes()
              if o["level"]=="A0" for stage in ("initial","delayed")
              if (o["id"] in OUTCOMES or
                  catalog.public_task(catalog.task_id(o["id"],stage))["modality"] in ("hear","hear_action"))}
    result={}; additions=[]; contracts=[]; jobs=[]; seen=set(); clips=set()
    for t in tasks:
        if set(t)!={"id","outcome_id","stage","base_task_id","domain","modality","stimulus","prompt",
                    "assistance","availability","requirements","clip_id"}:
            raise ValueError("Invalid non-text recovery public fields")
        oid,stage,tid=t["outcome_id"],t["stage"],t["id"]
        pair=(oid,stage)
        if (pair not in expected or tid!=f"recovery.{oid}.{stage}.v1" or tid in seen
                or tid in catalog._tasks or pair in result or tid not in by_id or tid not in BY_TASK):
            raise ValueError("Unexpected or duplicate non-text recovery identity")
        base=catalog.public_task(catalog.task_id(oid,stage))
        key=by_id[tid]
        base_key=catalog.scorer_reference(base["id"])
        recipe=BY_TASK[tid]
        mode=t["modality"]
        if (t["base_task_id"]!=base["id"] or any(t[field]!=base[field] for field in
                ("domain","modality","requirements","assistance","availability"))
                or t["assistance"]!="none" or not _nonempty(t["prompt"]) or not isinstance(t["stimulus"],str)
                or set(key)!={"task_id","outcome_id","criterion","dimensions","status","segments","role"}
                or key["outcome_id"]!=oid or key["dimensions"]!=base_key["dimensions"]
                or key["status"]!=base_key["status"] or not _nonempty(key["criterion"])):
            raise ValueError("Non-text reserve changes base modality or rubric")
        valid_kinds={"say":{"spoken"},"hear_say":{"spoken"},"dialogue":{"spoken"},
                     "hear_action":{"action"},"hear":{"spelling","numbers","aliases","contrast","rubric"}}
        if recipe["kind"] not in valid_kinds.get(mode,set()):
            raise ValueError("Recovery executor differs from task modality")
        public=(t["prompt"],t["stimulus"])
        originals=[catalog.public_task(catalog.task_id(oid,s)) for s in ("initial","delayed")]
        if any(public==(x["prompt"],x["stimulus"]) for x in originals) or any(
                other["outcome_id"]==oid and public==(other["prompt"],other["stimulus"])
                for other,_ in additions):
            raise ValueError("Repeated recovery stimulus")
        segments=key["segments"]
        if (not isinstance(segments,list) or len(segments)>8 or any(
                not isinstance(seg,dict) or set(seg)!={"speaker","text","direction"}
                or seg["speaker"]!="A" or not _nonempty(seg["text"]) or not _nonempty(seg["direction"])
                or len(seg["text"])>500 or len(seg["direction"])>500 for seg in segments)):
            raise ValueError("Invalid independent reserve audio script")
        if bool(segments)!=bool(base["clip_id"]) or bool(segments)!=bool(t["clip_id"]):
            raise ValueError("New clip required for each audio reserve")
        if segments:
            cid=t["clip_id"]
            if cid!="clip."+tid or cid in clips or any(cid==x["clip_id"] for x in originals):
                raise ValueError("Reserve may not reuse a clip")
            # Original diagnostic clips must not be replayed as a new form,
            # even under a different identifier.
            words=lambda ss: " ".join(" ".join(s["text"].casefold().split()) for s in ss)
            if any(words(segments)==words(catalog._contexts[x["id"]]["segments"]) for x in originals):
                raise ValueError("Repeated original audio script")
            if any(j["outcome_id"]==oid and words(j["segments"])==words(segments) for j in jobs):
                raise ValueError("Repeated reserve audio script")
            clips.add(cid)
            jobs.append({"clip_id":cid,"task_id":tid,"outcome_id":oid,"segments":deepcopy(segments)})
        if mode=="dialogue":
            if not _nonempty(key["role"]) or not recipe.get("cues") or recipe["cues"][0] is None:
                raise ValueError("Missing private dialogue role")
        elif key["role"] is not None:
            raise ValueError("Unexpected role in non-dialogue recovery")
        if mode in ("say","hear_say") and recipe.get("cues")!=[None]:
            raise ValueError("Unexpected interlocutor in single-response reserve")
        contracts.append([base["id"],base["outcome_id"],base["domain"],base["modality"],
                          base["prompt"],base["stimulus"],base_key["criterion"],base_key["dimensions"],
                          base["requirements"],base["clip_id"],base["availability"],base["assistance"],
                          catalog.examiner_role(base["id"])])
        seen.add(tid)
        result[pair]=(tid,)
        additions.append(({k:v for k,v in t.items() if k not in ("stage","base_task_id")},key))
    if (set(result)!=expected or seen!=set(by_id) or seen!=set(BY_TASK)
            or _sha(_canonical(contracts))!=index["base_catalog_sha256"]):
        raise ValueError("Incomplete or changed non-text recovery base catalogue")
    for task,key in additions:
        catalog._add(task,key)
    return result,index_sha,jobs


def recording_jobs(root):
    """Private render candidates only; full base linkage checked by catalog.
    Do not instantiate a second validated CoursePackage on every audio read.
    """
    tasks,keys,index,_=read_bank(root)
    if index is None:
        return []
    by_id={k["task_id"]:k for k in keys}
    if len(by_id)!=len(keys) or len(tasks)!=len(keys) or {t["id"] for t in tasks}!=set(BY_TASK) or set(by_id)!=set(BY_TASK):
        raise ValueError("Incomplete reserve recording catalogue")
    result=[]
    for t in tasks:
        segments=by_id[t["id"]]["segments"]
        if not isinstance(segments,list) or bool(segments)!=bool(t["clip_id"]):
            raise ValueError("Reserve clip script missing or unexpected")
        if not segments:
            continue
        if (t["modality"] not in ("hear","hear_action","hear_say")
                or t["clip_id"]!="clip."+t["id"] or not 1<=len(segments)<=8
                or any(not isinstance(seg,dict) or set(seg)!={"speaker","text","direction"}
                       or seg["speaker"]!="A" or not _nonempty(seg["text"]) or not _nonempty(seg["direction"])
                       or len(seg["text"])>500 or len(seg["direction"])>500 for seg in segments)):
            raise ValueError("Invalid reserve clip")
        result.append({"clip_id":t["clip_id"],"task_id":t["id"],"segments":deepcopy(segments)})
    return result
