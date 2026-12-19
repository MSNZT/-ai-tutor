"""Local corpus-informed lexical authoring. Plan -> generate -> stage, never auto-publish.

Only canonical candidate spellings and original course context are sent to DeepSeek.
Source ranks, learner data, databases, keys and reference files stay local.
"""
import argparse
import collections
import contextlib
import copy
import fcntl
import hashlib
import json
import math
import os
import re
import shutil
import tempfile
import time
import sys
import urllib.request
from pathlib import Path

if __package__:
    from . import lexical_batch as batch, lexical_placement as placement
    from .lexical_completion import policy, report, ranked_reference, efllex_reference
    from .lexical_breadth_audit import LEVELS, inventory
else:
    import lexical_batch as batch
    import lexical_placement as placement
    from lexical_completion import policy, report, ranked_reference, efllex_reference
    from lexical_breadth_audit import LEVELS, inventory

ROOT = Path(__file__).resolve().parent
FLASH_MODEL = "deepseek-flash"
PRO_MODEL = "deepseek-v4-pro"
VERSION = 3
# Peak, uncached USD / 1M tokens; user can override. Not a billing guarantee.
INPUT_PRICE = 0.30
OUTPUT_PRICE = 1.20
PRO_INPUT_PRICE = 1.32
PRO_OUTPUT_PRICE = 3.96
# Reasoning tokens also consume output budget; leave room for JSON.
PLACEMENT_MAX = 6000
GEN_MAX = 7000
REVIEW_MAX = 4000
ROUTING = {
    "placement":{"model":PRO_MODEL,"thinking":"disabled","max_tokens":PLACEMENT_MAX},
    "generate":{"model":FLASH_MODEL,"thinking":"disabled","max_tokens":GEN_MAX},
    "review":{"model":PRO_MODEL,"thinking":"disabled","max_tokens":REVIEW_MAX},
}
GEN_SYSTEM = """Author original English materials for Russian speakers from the approved sense placement.
Return JSON only: {"packs":[{"level":"A1","phase":"a1.phase.01","outcome_id":"en.a1.lexis.01.o01","title":"Тема","scene":"Понятное объяснение по-русски.","context":"English context containing every target.","question":"English open conversation question.","items":[{"expression":"word","meaning_ru":"approved gloss","pos":"noun","example":"An English example with target.","cloze":"A different sentence with ___.","recall":"Another distinct sentence with ___."}]}]}.
Keep exactly one pack per approved group, in the same order, matching level, phase, outcome and item order. Copy expression, POS and Russian gloss exactly; do not change the approved sense or scope. Use natural collocations, realistic contexts and grammar available in the phase prefix. Avoid unknown required language; explain unfamiliar expressions in Russian before asking for speech. Productive items: cloze and recall each have exactly one blank, both take the exact canonical spelling, neither reveals the answer. Receptive items: cloze is empty string; recall is a distinct complete English context containing the target, no blank. Never demand production of receptive words. All contexts distinct from example. A0 uses a short repeat-after-me model, not an open question. Every target occurs in its example and context. Do not include additional fields, copyrighted examples, ratings or learner data."""
REVIEW_SYSTEM = """Act as a critical English/Russian curriculum editor, not the author. Return JSON only: {"approved":true,"issues":[]} or {"approved":false,"issues":[{"word":"target","reason":"specific problem"}]}. Review approved placement and each target's actual sense (including whether an extension truly differs from existing senses), CEFR difficulty, Russian gloss, grammar, idiomatic usage, exact canonical answer in both distinct blanks for productive items; distinct recognition context and no forced output for receptive items; context coherence, thematic scope and prerequisites. A0 must model known/simple constructions and not ask for untaught open speech. Reject a whole chunk if any material is misleading, unnatural, advanced for level, ambiguous for the indicated sense, or incorrectly scoped. Do not silently rewrite. Approval is only machine editorial screening, never learner mastery or expert review."""


def canonical_json(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(obj):
    return hashlib.sha256(canonical_json(obj).encode()).hexdigest()


def read(path):
    return json.loads(Path(path).read_bytes())


def atomic_write(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            json.dump(obj, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def fingerprint(root):
    root = Path(root)
    names = ("manifest.json", "trajectory.json", "outcomes.json",
             "lexical_completion_policy.json", "authoring/lexis/grammar_focus.json")
    return digest({name: hashlib.sha256((root / name).read_bytes()).hexdigest()
                   for name in names})


def letters(i):
    # Existing compiler accepts letters/underscores only.
    if type(i) is not int or i < 0:
        raise ValueError("Invalid index")
    result = ""
    while True:
        result = chr(97 + i % 26) + result
        i = i // 26 - 1
        if i < 0:
            return result


def chunk_words(words, size):
    if not 2 <= size <= 24:
        raise ValueError("Chunk size must be 2–24")
    groups = [words[i:i + size] for i in range(0, len(words), size)]
    if groups and len(groups[-1]) == 1:
        if len(groups) == 1:
            return [], groups[0]
        if len(groups[-2]) == 2:
            groups[-2].extend(groups.pop())
        else:
            groups[-1].insert(0, groups[-2].pop())
    return groups, []


def scopes(root, level):
    trajectory = read(Path(root) / "trajectory.json")["levels"][level]
    outcomes = {o["id"]: o["statement"] for o in read(Path(root) / "outcomes.json")["outcomes"]}
    return [{"phase": p["id"], "phase_title": p["title"], "phase_goal": p["goal"],
             "outcome_id": oid, "statement": outcomes[oid]}
            for p in trajectory for oid in p["outcomes"]
            if oid.startswith("en." + level.lower() + ".lexis.")]


def earliest_reference_band(row):
    """Same earliest meaningful-signal heuristic as the local learning lexicon.

    A positive occurrence alone is not sufficient. Compare each band against
    ten percent of this word's peak. A0 has no independent EFLLex band.
    This is still only a corpus proxy, not a verified CEFR assignment.
    """
    values=row["band_max"]
    peak=max(values[l] for l in LEVELS[1:])
    if peak<=0:
        return None
    return next((l for l in LEVELS[1:] if values[l]>0 and values[l]>=peak*.1),None)


def covered_forms(root,p):
    """All existing standalone spellings, including non-quota number records."""
    return {h for s in inventory(root,"C1")
            if (h:=batch.canonical_form(s["expression"],p)) is not None}


def make_plan(root, ngsl, efllex, *, through="C1", size=16, limit=None,
              from_level="A0", per_level_limit=None, extension_limit=0, word_column="word", rank_column="rank"):
    """Read both references locally. Frequency is a proposal, not a CEFR assignment."""
    root = Path(root)
    if (through not in LEVELS or from_level not in LEVELS or LEVELS.index(from_level)>LEVELS.index(through)
            or any(v is not None and (type(v) is not int or v<2) for v in (limit,per_level_limit))
            or type(extension_limit) is not int or not 0<=extension_limit<=500):
        raise ValueError("Invalid plan scope")
    p = policy(root)
    existing = report(root)
    ng, ng_sha = ranked_reference(ngsl, p, word_column, rank_column) if ngsl else ([],None)
    ef_diagnostics={}
    ef, ef_sha = efllex_reference(efllex,p,diagnostics=ef_diagnostics)
    rank = {r["headword"]: r["rank"] for r in ng}
    all_covered=covered_forms(root,p)
    grammar=existing["grammar_focus"]["links"]
    excluded=all_covered | set(existing["headwords"]) | set(grammar)
    # A grammar-focused spelling is not evidence that all senses are covered.
    # Keep a visible separate review lane rather than silently deleting it.
    grammar_review=[{"headword":r["headword"],"covered_scope":grammar[r["headword"]],
                     "reference_band":earliest_reference_band(r),
                     "status":"review_other_uses_separately_not_full_coverage"}
                    for r in sorted(ef,key=lambda r:r["headword"])
                    if r["headword"] in grammar]
    candidate_pools={l:[] for l in LEVELS[1:]}
    for row in ef:
        if row["headword"] in excluded:
            continue
        band=earliest_reference_band(row)
        if band:
            candidate_pools[band].append(row)
    reserved = set()
    chunks, summary = [], {}
    for level in LEVELS[LEVELS.index(from_level):LEVELS.index(through) + 1]:
        band = "A1" if level == "A0" else level
        # Do not let a pilot cap or a full lower-level quota push leftover
        # beginner words into later bands. A0 and A1 share the A1 pool;
        # subsequent bands draw only their own earliest meaningful signals.
        rows = [r for r in candidate_pools[band] if r["headword"] not in reserved]
        rows.sort(key=lambda r: (r["headword"] not in rank,
                                rank.get(r["headword"], 10**12),
                                -r["band_max"][band], -r["total_max"], r["headword"]))
        target = p["cumulative_headword_targets"][level]
        need = max(0, target - existing["levels"][level]["cumulative_headwords"] - len(reserved))
        allowed = need if limit is None else min(need, max(0, limit - len(reserved)))
        if per_level_limit is not None:
            allowed = min(allowed,per_level_limit)
        groups, leftover = chunk_words([r["headword"] for r in rows[:allowed]], size)
        selected = [w for g in groups for w in g]
        summary[level] = {"existing_cumulative": existing["levels"][level]["cumulative_headwords"],
                          "target": target, "new_planned": len(selected),
                          "projected_cumulative": existing["levels"][level]["cumulative_headwords"] + len(reserved) + len(selected),
                          "unfilled": need - len(selected),
                          "available_band_candidates":len(rows),
                          "remaining_band_candidates":len(rows)-len(selected),
                          "unpaired": leftover}
        reserved.update(selected)
        for group in groups:
            chunks.append({"id": letters(len(chunks)), "level": level, "words": group, "kind":"new"})
    # Optional second lane: high-utility known headwords with later-level
    # corpus signals; only the placement pass can propose a genuinely new sense.
    authored_senses=placement.old_senses(root,list(existing["headwords"])) if extension_limit else {}
    ext_count=0
    ext_by_level={}
    for row in sorted(ef,key=lambda r:(rank.get(r["headword"],10**12),-r["total_max"],r["headword"])):
        if ext_count>=extension_limit:
            break
        w=row["headword"]
        old=existing["headwords"].get(w)
        if not old or w in existing["grammar_focus"]["links"] or old["forms"]!=[w]:
            continue
        if not authored_senses.get(w):
            continue
        latest=max(LEVELS.index(s["level"]) for s in authored_senses[w])
        options=[l for l in LEVELS[max(latest+1,LEVELS.index(from_level)):LEVELS.index(through)+1]
                 if l!="A0" and row["band_max"][l]>0]
        if options:
            level=max(options,key=lambda l:row["band_max"][l])
            ext_by_level.setdefault(level,[]).append(w)
            ext_count+=1
    ext_leftover=[]
    for level,words in sorted(ext_by_level.items(),key=lambda x:LEVELS.index(x[0])):
        groups,left=chunk_words(words,size)
        ext_leftover.extend(left)
        for group in groups:
            chunks.append({"id":letters(len(chunks)),"level":level,"words":group,"kind":"extension"})
    return {"schema_version": VERSION, "course": fingerprint(root),
            "extension_candidates":ext_count-len(ext_leftover),"unpaired_extensions":ext_leftover,
            "grammar_review":grammar_review,
            "selection_diagnostics":{"earliest_band_rule":"first_positive_at_least_10_percent_of_peak",
                "grammar_review_forms":len(grammar_review),
                "excluded_existing_nonquota_forms":len(all_covered-set(existing["headwords"])),
                "candidate_pool_sizes":{l:len(rows) for l,rows in candidate_pools.items()}},
            "sources": {"ngsl_sha256": ng_sha, "efllex_sha256": ef_sha,
                        "efllex_import":ef_diagnostics},
            "through": through, "from_level": from_level, "summary": summary, "chunks": chunks,
            "warning": "Corpus-informed draft placement only; not CEFR certification. No reference rows are exported to course."}


def validate_plan(root, plan):
    if plan.get("schema_version") != VERSION or plan.get("course") != fingerprint(root):
        raise ValueError("Course changed since planning; create a new workspace")
    p = policy(root)
    r = report(root)
    known=set(r["headwords"])
    all_covered=covered_forms(root,p)
    grammar=set(r["grammar_focus"]["links"])
    seen=set()
    if plan.get("from_level") not in LEVELS or plan.get("through") not in LEVELS:
        raise ValueError("Invalid plan levels")
    start,end=LEVELS.index(plan["from_level"]),LEVELS.index(plan["through"])
    if start>end:
        raise ValueError("Invalid plan level range")
    for i, chunk in enumerate(plan["chunks"]):
        if (set(chunk) != {"id", "level", "words","kind"} or chunk["id"] != letters(i)
                or chunk["kind"] not in ("new","extension")
                or chunk["level"] not in LEVELS[start:end+1] or not isinstance(chunk["words"],list)
                or not 2 <= len(chunk["words"]) <= 25):
            raise ValueError("Invalid planned chunk")
        for w in chunk["words"]:
            if (not isinstance(w,str) or batch.canonical_form(w,p)!=w or w in seen or w in grammar
                    or (w in known)!=(chunk["kind"]=="extension")
                    or (chunk["kind"]=="new" and w in all_covered)):
                raise ValueError("Invalid or duplicate planned target")
            seen.add(w)


def generation_prompt(root, plan, chunk, assignment):
    return canonical_json({"assignment":assignment["groups"],
                           "curriculum":placement.assigned_context(placement.context(root,plan,chunk),assignment)})


def normalize_response(root, plan, chunk, assignment, result):
    ctx=placement.context(root,plan,chunk)
    placement.validate(root,plan,chunk,assignment,ctx)
    if not isinstance(result,dict) or set(result)!={"packs"} or not isinstance(result["packs"],list):
        raise ValueError("Invalid generation JSON")
    packs=result["packs"]
    if len(packs)!=len(assignment["groups"]):
        raise ValueError("Model changed placement group count")
    for i,(pack,group) in enumerate(zip(packs,assignment["groups"])):
        if not isinstance(pack,dict) or set(pack)!=batch.PACK_FIELDS-{"slug"}:
            raise ValueError("Invalid generated pack")
        if any(pack[k]!=group[k] for k in ("level","phase","outcome_id")) or not isinstance(pack["items"],list):
            raise ValueError("Model changed approved scope")
        if len(pack["items"])!=len(group["items"]):
            raise ValueError("Model changed approved group")
        pack["slug"]="chunk_"+chunk["id"]+"_"+letters(i)
        for item,assigned in zip(pack["items"],group["items"]):
            if not isinstance(item,dict) or set(item)!=batch.ITEM_FIELDS:
                raise ValueError("Invalid generated item")
            if any(item[k]!=assigned[k] for k in ("expression","meaning_ru","pos")):
                raise ValueError("Model changed approved sense")
            item["learning_target"]=assigned["learning_target"]
            if chunk.get("kind")=="extension":
                item["extends_sense_ids"]=sorted(s["id"] for s in ctx["existing_senses"][item["expression"]])
    if packs:
        obj={"schema_version":1,"id":batch_id(plan),"provenance":"original_project_draft","packs":packs}
        batch.plan(root,obj)
    return packs


def batch_id(plan):
    return "auto_" + digest(plan)[:16].translate(str.maketrans("0123456789", "ghijklmnop"))


def review_approved(response):
    if (not isinstance(response, dict) or set(response) != {"approved", "issues"}
            or type(response["approved"]) is not bool or not isinstance(response["issues"], list)):
        raise ValueError("Invalid review JSON")
    for issue in response["issues"]:
        if (not isinstance(issue, dict) or set(issue) != {"word", "reason"}
                or not all(isinstance(v, str) and v.strip() for v in issue.values())):
            raise ValueError("Invalid review issue")
    if response["approved"] == bool(response["issues"]):
        raise ValueError("Contradictory review")
    return response["approved"]


def request_body(system, prompt, phase):
    route=ROUTING[phase]
    body={"model":route["model"],"messages":[{"role":"system","content":system},
                                           {"role":"user","content":prompt}],
          "response_format":{"type":"json_object"},"thinking":{"type":route["thinking"]},
          "stream":True,"stream_options":{"include_usage":True},"max_tokens":route["max_tokens"]}
    if "reasoning_effort" in route:
        body["reasoning_effort"]=route["reasoning_effort"]
    return body


def tariffs(input_price=INPUT_PRICE,output_price=OUTPUT_PRICE,
            pro_input_price=PRO_INPUT_PRICE,pro_output_price=PRO_OUTPUT_PRICE):
    prices={FLASH_MODEL:(input_price,output_price),PRO_MODEL:(pro_input_price,pro_output_price)}
    if not all(math.isfinite(x) and x>0 for rates in prices.values() for x in rates):
        raise ValueError("Positive finite model prices required")
    return prices


def request_estimate(body,prices):
    return estimate(body,*prices[body["model"]])


def estimate(body, input_price, output_price):
    # Deliberately conservative approximation: UTF-8 bytes + framing margin.
    # Actual billed tokens/rates can differ; this is a local estimated guard.
    input_bound = len(canonical_json(body).encode()) + 512
    return (input_bound * input_price + body["max_tokens"] * output_price) / 1_000_000


class StreamResponseError(ValueError):
    """Fixed diagnostic codes only; never persist response text or credentials."""


def parse_deepseek_stream(response, *, progress=None, deadline=None):
    """Read SSE incrementally; accept only a complete successful JSON response."""
    parts=[]
    usage={}
    finish=None
    seen_done=False
    event=[]
    total=0
    last_progress=time.monotonic()
    stage="waiting"
    while True:
        if deadline is not None and time.monotonic()>=deadline:
            raise StreamResponseError("stream_deadline")
        raw=response.readline(1_048_577)
        if not raw:
            break
        total+=len(raw)
        if len(raw)>1_048_576 or total>16_000_000:
            raise StreamResponseError("stream_size_limit")
        if not raw.endswith(b"\n"):
            raise StreamResponseError("incomplete_sse_line")
        line=raw.decode("utf-8").rstrip("\r\n")
        if progress is not None and time.monotonic()-last_progress>=30:
            progress(stage)
            last_progress=time.monotonic()
        if line.startswith(":"):
            continue  # keep-alive
        if line:
            if line.startswith("data:"):
                value=line[5:]
                event.append(value[1:] if value.startswith(" ") else value)
            continue  # standard SSE metadata fields
        if not event:
            continue
        data="\n".join(event)
        event.clear()
        if data=="[DONE]":
            seen_done=True
            break
        try:
            obj=json.loads(data)
        except (ValueError,TypeError):
            raise StreamResponseError("invalid_sse_json") from None
        if not isinstance(obj,dict):
            raise StreamResponseError("invalid_sse_payload")
        if obj.get("error") is not None:
            raise StreamResponseError("provider_stream_error")
        if isinstance(obj.get("usage"),dict):
            usage=obj["usage"]
        choices=obj.get("choices")
        if not isinstance(choices,list) or len(choices)>1:
            raise StreamResponseError("invalid_stream_choices")
        if not choices:  # compatibility with separate usage-only events
            if not isinstance(obj.get("usage"),dict):
                raise StreamResponseError("empty_stream_choices")
            continue
        choice=choices[0]
        if not isinstance(choice,dict) or choice.get("index",0)!=0 or finish is not None:
            raise StreamResponseError("unexpected_stream_choice")
        delta=choice.get("delta")
        if not isinstance(delta,dict):
            raise StreamResponseError("invalid_stream_delta")
        if delta.get("reasoning_content") and stage=="waiting":
            stage="reasoning"
        content=delta.get("content")
        if content is not None:
            if not isinstance(content,str):
                raise StreamResponseError("invalid_stream_content")
            if content:
                stage="answer"
                parts.append(content)
        reason=choice.get("finish_reason")
        if reason is not None:
            finish=reason
            if reason!="stop":
                allowed={"length","content_filter","tool_calls","insufficient_system_resource","aborted"}
                raise StreamResponseError("finish_"+(reason if isinstance(reason,str) and reason in allowed else "unknown"))
    if not seen_done or finish!="stop":
        raise StreamResponseError("stream_incomplete")
    try:
        content=json.loads("".join(parts))
    except (ValueError,TypeError):
        raise StreamResponseError("invalid_final_json") from None
    if not isinstance(content,dict):
        raise StreamResponseError("invalid_final_object")
    counters={k:usage[k] for k in ("prompt_tokens","completion_tokens")
              if type(usage.get(k)) is int and usage[k]>=0}
    details=usage.get("completion_tokens_details")
    if isinstance(details,dict) and type(details.get("reasoning_tokens")) is int and details["reasoning_tokens"]>=0:
        counters["reasoning_tokens"]=details["reasoning_tokens"]
    return content,counters


def call_deepseek(body,key):
    req=urllib.request.Request("https://api.deepseek.com/chat/completions",
                               data=canonical_json(body).encode(),
                               headers={"Authorization":"Bearer "+key,"Content-Type":"application/json",
                                        "Accept":"text/event-stream","Accept-Encoding":"identity"},
                               method="POST")
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):
            return None
    # Inactivity timeout, not a 300-second total request timeout.
    # No automatic retry: an interrupted response may still be billed.
    deadline=time.monotonic()+1800
    with urllib.request.build_opener(NoRedirect()).open(req,timeout=300) as response:
        if response.headers.get_content_type()!="text/event-stream":
            raise StreamResponseError("unexpected_content_type")
        return parse_deepseek_stream(response,deadline=deadline,
            progress=lambda stage: print("DeepSeek stream: "+stage+" (connection active)",
                                        file=sys.stderr,flush=True))


@contextlib.contextmanager
def lock(work):
    with (work / ".lock").open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


class ProviderRequestError(RuntimeError):
    pass


def checkpoint_contract(plan,prices,*,legacy=False,compact_v1=False,review_v1=False):
    routing=ROUTING
    if legacy or compact_v1 or review_v1:
        routing={**routing,"review":{"model":PRO_MODEL,"thinking":"enabled",
                                     "reasoning_effort":"high","max_tokens":8000}}
    prompt=placement.WIRE_SYSTEM_V1 if compact_v1 else placement.WIRE_SYSTEM
    if legacy:
        routing={**routing,"placement":{"model":PRO_MODEL,"thinking":"enabled",
                                        "reasoning_effort":"high","max_tokens":12000}}
        prompt=placement.SYSTEM
    return digest({"plan":plan,"routing":routing,"prices":prices,"placement":prompt,
                   "gen":GEN_SYSTEM,"review":REVIEW_SYSTEM})


def upgrade_place(root,work,plan,prices):
    """Migrate only known failed-only checkpoints; preserve every charge reserve."""
    validate_plan(root,plan)
    path=work/"state.json"
    if not path.exists():
        return {"upgraded":False,"reason":"no checkpoint","paid_calls":0}
    state=read(path)
    if state.get("plan_digest")!=digest(plan):
        raise ValueError("Checkpoint belongs to another plan")
    new_contract=checkpoint_contract(plan,prices)
    if state.get("contract")==new_contract:
        return {"upgraded":False,"reason":"already current","paid_calls":0}
    legacy=state.get("contract")==checkpoint_contract(plan,prices,legacy=True)
    compact_v1=state.get("contract")==checkpoint_contract(plan,prices,compact_v1=True)
    if not (legacy or compact_v1):
        raise ValueError("Not a recognized legacy contract with these tariffs")
    if any(row.get("status") not in ("failed","pending") or set(row)-{"status","error"}
           for row in state["chunks"].values()):
        raise ValueError("Checkpoint contains accepted material; manual migration required")
    if any(c.get("phase")!="placement" or c.get("status") not in ("received","failed_or_unknown")
           for c in state["calls"]):
        raise ValueError("Checkpoint has non-placement or unresolved request history")
    backup=work/("state.before-compact-placement.json" if legacy else "state.before-singleton-placement.json")
    if backup.exists():
        if read(backup)!=state:
            raise ValueError("Existing migration backup differs")
    else:
        atomic_write(backup,state)
    state["contract"]=new_contract
    atomic_write(path,state)
    return {"upgraded":True,"preserved_calls":len(state["calls"]),
            "preserved_reserve_usd":round(sum(c["reserved_usd"] for c in state["calls"]),6),
            "backup":str(backup),"paid_calls":0}


def upgrade_review(root,work,plan,prices):
    """Explicit, free migration of the old high-thinking review contract.

    Keep all requests, failures, drafts and existing valid approvals intact.
    Never silently retry a request or reset a budget.
    """
    validate_plan(root,plan)
    path=work/"state.json"
    state=read(path)
    if state.get("plan_digest")!=digest(plan):
        raise ValueError("Checkpoint belongs to another plan")
    new_contract=checkpoint_contract(plan,prices)
    if state.get("contract")==new_contract:
        return {"upgraded":False,"reason":"already current","paid_calls":0}
    if state.get("contract")!=checkpoint_contract(plan,prices,review_v1=True):
        raise ValueError("Not a recognized previous review contract with these tariffs")
    if any(c.get("status") not in ("received","failed_or_unknown") for c in state["calls"]):
        raise ValueError("Unresolved reserved request; inspect before migration")
    known={c["id"]:c for c in plan["chunks"]}
    for cid,row in state["chunks"].items():
        if cid not in known:
            raise ValueError("Unknown checkpoint chunk")
        if "placement" in row:
            placement.validate(root,plan,known[cid],row["placement"])
        if "packs" in row:
            checked=normalize_response(root,plan,known[cid],row["placement"],raw_generated_packs(row["packs"]))
            if checked!=row["packs"]:
                raise ValueError("Saved canonical draft differs from reconstruction")
        if row.get("status")=="approved":
            if not review_approved(row.get("review")) or row.get("reviewed_packs_digest")!=digest(row["packs"]):
                raise ValueError("Existing approval is not bound to the exact draft")
    backup=work/"state.before-bounded-review.json"
    if backup.exists() and read(backup)!=state:
        raise ValueError("Existing migration backup differs")
    if not backup.exists():
        atomic_write(backup,state)
    state["contract"]=new_contract
    atomic_write(path,state)
    return {"upgraded":True,"paid_calls":0,"preserved_calls":len(state["calls"]),
            "preserved_reserve_usd":round(sum(c["reserved_usd"] for c in state["calls"]),6),
            "backup":str(backup),"routing":ROUTING["review"],
            "note":"No status changes or paid retries; saved drafts retained."}


def select_chunks(plan,chunk_id=None):
    """Select a paid pilot without changing plan identity or checkpoint budget."""
    if chunk_id is None:
        return plan["chunks"]
    selected=[c for c in plan["chunks"] if c["id"]==chunk_id]
    if len(selected)!=1:
        raise ValueError("Unknown or ambiguous chunk: "+str(chunk_id))
    return selected


def raw_generated_packs(packs):
    """Recover provider-shaped data from canonical draft packs without metadata."""
    return {"packs":[{**{k:v for k,v in p.items() if k not in ("slug","items")},
                       "items":[{k:v for k,v in item.items() if k in batch.ITEM_FIELDS}
                                for item in p["items"]]} for p in packs]}


def preflight_generated_packs(root,plan,chunk,assignment,packs):
    """Run the actual compiler/loader in a disposable copy before paying for review."""
    if not packs:
        raise ValueError("No generated material to compile")
    checked=normalize_response(root,plan,chunk,assignment,raw_generated_packs(packs))
    if checked!=packs:
        raise ValueError("Generated packs differ from their canonical placement")
    return batch.run(root,{"schema_version":1,"id":batch_id(plan)+"_a",
                           "provenance":"original_project_draft","packs":checked},apply=False)


def repair_generation(root,work,plan,prices,revision):
    """Import an explicit editorial revision of a saved response, without API calls.

    Bind to the exact plan, assignment and received generation. Validate and
    compile in an isolated course copy before changing the checkpoint.
    """
    validate_plan(root,plan)
    if not isinstance(revision,dict) or set(revision)!={"chunk","plan_digest","placement_digest",
                                                        "source_response_digest","response"}:
        raise ValueError("Invalid editorial revision")
    cid=revision["chunk"]
    chunk=select_chunks(plan,cid)[0] if isinstance(cid,str) else None
    if chunk is None or revision["plan_digest"]!=digest(plan):
        raise ValueError("Revision belongs to another plan or chunk")
    path=work/"state.json"
    state=read(path)
    if state.get("plan_digest")!=digest(plan) or state.get("contract")!=checkpoint_contract(plan,prices):
        raise ValueError("Checkpoint contract mismatch")
    if any(c.get("status")=="reserved" for c in state["calls"]):
        raise ValueError("Unresolved reserved request")
    row=state["chunks"].get(cid,{})
    if row.get("status") not in ("failed","awaiting_review") or "placement" not in row:
        raise ValueError("Only unapproved generated drafts may be edited")
    if digest(row["placement"])!=revision["placement_digest"]:
        raise ValueError("Placement changed since editorial revision")
    matches=[(i,c) for i,c in enumerate(state["calls"],1)
             if c.get("chunk")==cid and c.get("phase")=="generate" and c.get("status")=="received"]
    if not matches:
        raise ValueError("No received generation to repair")
    i,entry=matches[-1]
    expected=f"responses/call-{i:06d}.json"
    if entry.get("response_path")!=expected:
        raise ValueError("Unexpected generation response path")
    original=read(work/expected)
    if (original.get("chunk")!=cid or original.get("phase")!="generate"
            or digest(original)!=revision["source_response_digest"]):
        raise ValueError("Source response differs from editorial revision")
    packs=normalize_response(root,plan,chunk,row["placement"],copy.deepcopy(revision["response"]))
    if not packs:
        raise ValueError("Revision has no generated material")
    staged=preflight_generated_packs(root,plan,chunk,row["placement"],packs)
    # Archive the previous row and original revision; never overwrite paid responses.
    record={"revision":revision,"previous_row":row,"source_path":expected}
    name="responses/editor-"+cid+"-"+digest(record)[:20]+".json"
    dest=work/name
    if dest.exists() and read(dest)!=record:
        raise ValueError("Editorial archive conflict")
    if not dest.exists():
        atomic_write(dest,record)
    state["chunks"][cid]={"status":"awaiting_review","placement":row["placement"],"packs":packs}
    state.setdefault("editor_revisions",[]).append({"chunk":cid,"path":name,"digest":digest(record)})
    atomic_write(path,state)
    return {"chunk":cid,"status":"awaiting_review","packs":len(packs),
            "words":sum(len(p["items"]) for p in packs),"paid_calls":0,
            "reserved_estimated_usd":round(sum(c["reserved_usd"] for c in state["calls"]),6),
            "staged_validation":staged,"revision_path":name,
            "note":"Local editorial revision; Pro review still required. Active course unchanged."}


def generate(root, work, plan, *, budget, max_calls, input_price=INPUT_PRICE, output_price=OUTPUT_PRICE,
             pro_input_price=PRO_INPUT_PRICE,pro_output_price=PRO_OUTPUT_PRICE,
             retry_failed=False, client=None, mode="all",chunk_id=None):
    selected=select_chunks(plan,chunk_id)
    prices=tariffs(input_price,output_price,pro_input_price,pro_output_price)
    if (not math.isfinite(budget) or budget<=0
            or type(max_calls) is not int or max_calls < 1):
        raise ValueError("Positive finite budget, prices and call limit required")
    if mode not in ("all","place","generate"):
        raise ValueError("Invalid run mode")
    validate_plan(root, plan)
    if client is None:
        key = os.environ.get("DEEPSEEK_API_KEY")
        if not key:
            raise ValueError("Set DEEPSEEK_API_KEY in environment")
        client = lambda body: call_deepseek(body, key)
    path = work / "state.json"
    contract=checkpoint_contract(plan,prices)
    state=read(path) if path.exists() else {"contract":contract,"plan_digest":digest(plan),"calls":[],"chunks":{}}
    if state["contract"]!=contract or state.get("plan_digest")!=digest(plan):
        raise ValueError("Workspace contract changed; run upgrade-review for the previous review route, or upgrade-place for recognized older placement checkpoints.")
    if any(c.get("status")=="reserved" for c in state["calls"]):
        raise ValueError("Unresolved reserved request; inspect checkpoint before retrying.")
    if mode=="generate":
        for chunk in selected:
            row=state["chunks"].get(chunk["id"],{})
            if "placement" not in row:
                raise ValueError("Finish placement first; use place --retry-failed for unplaced failures")
            placement.validate(root,plan,chunk,row["placement"])
    calls_this_run = 0

    def request(body, cid, phase):
        nonlocal calls_this_run
        cost=request_estimate(body,prices)
        reserved = sum(c["reserved_usd"] for c in state["calls"])
        if calls_this_run >= max_calls or reserved + cost > budget:
            return None
        entry={"chunk":cid,"phase":phase,"model":body["model"],
               "thinking":body["thinking"]["type"],"max_tokens":body["max_tokens"],
               "transport":"sse","reserved_usd":cost,"status":"reserved"}
        state["calls"].append(entry)
        atomic_write(path, state)  # persist before network, even on timeout
        calls_this_run += 1
        print(f"DeepSeek {phase} chunk {cid}: {body['model']} (streaming)",
              file=sys.stderr,flush=True)
        try:
            result, usage = client(body)
        except Exception as exc:
            entry["status"] = "failed_or_unknown"
            entry["error_type"]=type(exc).__name__
            detail=str(exc) if isinstance(exc,StreamResponseError) else type(exc).__name__
            entry["diagnostic"]=detail
            atomic_write(path,state)
            raise ProviderRequestError("Request failed ("+detail+"); charge may be unknown") from None
        # Persist only the final parsed JSON, never chain-of-thought, headers
        # or API keys. Retain even responses rejected by subsequent validation.
        name=f"responses/call-{len(state['calls']):06d}.json"
        atomic_write(work/name,{"chunk":cid,"phase":phase,"response":result})
        entry.update(status="received",usage=usage,response_path=name)
        atomic_write(path,state)
        return result

    for chunk in selected:
        cid = chunk["id"]
        row = state["chunks"].setdefault(cid, {"status": "pending"})
        if mode=="place" and "placement" in row:
            continue
        if row["status"] in ("approved","deferred") or (row["status"]=="failed" and not retry_failed):
            continue
        if row["status"]=="failed" and retry_failed:
            if row.get("failure_phase")=="review_rejected" or (
                    isinstance(row.get("review"),dict) and row["review"].get("approved") is False):
                # Re-submitting an explicitly rejected draft is not a repair.
                row["error"]="Review rejected this draft; repair-generation is required"
                atomic_write(path,state)
                break
            saved=row.get("placement")
            saved_packs=row.get("packs")
            row.clear()
            if saved is not None:
                row.update(placement=saved,status="placed")
                if saved_packs is not None:
                    # An interrupted review must never re-buy Flash generation.
                    row.update(packs=saved_packs,status="awaiting_review")
            else:
                row["status"]="pending"
        phase="placement"
        try:
            if "placement" not in row:
                ctx=placement.context(root,plan,chunk)
                wire,scope_map,prereq_map=placement.wire_context(ctx)
                obj=request(request_body(placement.WIRE_SYSTEM,canonical_json(wire),"placement"),cid,"placement")
                if obj is None:
                    break
                decoded=placement.decode_wire(obj,scope_map,prereq_map)
                row["placement"]=placement.validate(root,plan,chunk,decoded,ctx)
                row["status"]="placed" if decoded["groups"] else "deferred"
                atomic_write(path,state)
            if mode=="place" or not row["placement"]["groups"]:
                continue
            phase="generate"
            if "packs" not in row:
                obj=request(request_body(GEN_SYSTEM,generation_prompt(root,plan,chunk,row["placement"]),"generate"),cid,"generate")
                if obj is None:
                    break
                row["packs"]=normalize_response(root,plan,chunk,row["placement"],obj)
                row["status"]="awaiting_review"
                atomic_write(path,state)
            phase="preflight"
            preflight_generated_packs(root,plan,chunk,row["placement"],row["packs"])
            phase="review"
            prompt=canonical_json({"placement":row["placement"],
                                   "curriculum":placement.assigned_context(placement.context(root,plan,chunk),row["placement"]),
                                   "packs":row["packs"]})
            obj = request(request_body(REVIEW_SYSTEM,prompt,"review"), cid, "review")
            if obj is None:
                break
            approved=review_approved(obj)
            row["review"]=obj
            if approved:
                row["status"]="approved"
                row["reviewed_packs_digest"]=digest(row["packs"])
            else:
                row.update(status="failed",failure_phase="review_rejected",
                           error="Pro rejected this draft; repair-generation is required")
                atomic_write(path,state)
                break
        except ProviderRequestError as exc:
            row["status"]="failed"
            row["failure_phase"]=phase
            row["error"]=str(exc)
            atomic_write(path,state)
            break
        except (ValueError, KeyError, TypeError) as exc:
            row["status"]="failed"
            row["failure_phase"]=phase
            row["error"]=str(exc)[:300]
            atomic_write(path,state)
            # Pause on contract validation failures instead of spending across
            # every remaining chunk with a potentially broken prompt.
            break
        atomic_write(path,state)
    if mode=="place":
        atomic_write(work/"placement_report.json",placement_report(root,plan,state))
    by_model={}
    for entry in state["calls"]:
        model=entry["model"]
        row=by_model.setdefault(model,{"calls":0,"reserved_estimated_usd":0.0,"reported_input_tokens":0,
                                      "reported_output_tokens":0,"reported_reasoning_tokens":0})
        row["calls"]+=1
        row["reserved_estimated_usd"]+=entry["reserved_usd"]
        for field,key in (("reported_input_tokens","prompt_tokens"),("reported_output_tokens","completion_tokens"),
                          ("reported_reasoning_tokens","reasoning_tokens")):
            row[field]+=entry.get("usage",{}).get(key,0)
    for row in by_model.values():
        row["reserved_estimated_usd"]=round(row["reserved_estimated_usd"],6)
    return {"routing":ROUTING,"by_model":by_model,
            "chunks": dict(collections.Counter(r["status"] for r in state["chunks"].values())),
            "planned_chunks":len(plan["chunks"]),"selected_chunks":[c["id"] for c in selected],
            "calls_this_run":calls_this_run,
            "deferred_words":sum(len(r.get("placement",{}).get("deferred",[])) for r in state["chunks"].values()),
            "reserved_estimated_usd": round(sum(c["reserved_usd"] for c in state["calls"]), 6),
            "reported_input_tokens": sum(c.get("usage", {}).get("prompt_tokens", 0) for c in state["calls"]),
            "reported_output_tokens": sum(c.get("usage", {}).get("completion_tokens", 0) for c in state["calls"]),
            "unknown_charge_calls": sum(c["status"] != "received" for c in state["calls"]),
            "note": "Estimate, not provider invoice or guaranteed cap. No course files modified."}


def run_pilot(root,work,plan,prices,*,budget,max_calls,client=None,resume_review=None):
    """Process independent chunks once, with one cumulative ledger and no blind retry.

    An explicitly selected interrupted review may resume first. Two consecutive
    content failures stop the run; any new provider failure stops immediately.
    Valid chunks remain saved, and nothing is published into the active course.
    Caller holds the workspace lock.
    """
    validate_plan(root,plan)
    if not math.isfinite(budget) or budget<=0 or type(max_calls) is not int or max_calls<1:
        raise ValueError("Positive finite budget and call limit required")
    path=work/"state.json"
    contract=checkpoint_contract(plan,prices)
    state=read(path) if path.exists() else {"contract":contract,"plan_digest":digest(plan),"calls":[],"chunks":{}}
    if state.get("contract")!=contract or state.get("plan_digest")!=digest(plan):
        raise ValueError("Checkpoint contract mismatch; run upgrade-review first")
    if any(c.get("status")=="reserved" for c in state["calls"]):
        raise ValueError("Unresolved reserved request")
    selected=list(plan["chunks"])
    if resume_review is not None:
        first=select_chunks(plan,resume_review)[0]
        row=state["chunks"].get(resume_review,{})
        # Allow rerunning the same command after the review already succeeded.
        if row.get("status") not in ("approved","deferred"):
            calls=[c for c in state["calls"] if c["chunk"]==resume_review]
            if not (row.get("status")=="failed" and row.get("failure_phase")=="review"
                    and row.get("packs") and calls and calls[-1].get("phase")=="review"
                    and calls[-1].get("status")=="failed_or_unknown"):
                raise ValueError("Only an interrupted provider review can be explicitly resumed")
        selected=[first]+[c for c in selected if c["id"]!=resume_review]
    start_calls=len(state["calls"])
    consecutive_failures=0
    attempted=[]
    stop_reason="queue_exhausted"
    for chunk in selected:
        cid=chunk["id"]
        row=state["chunks"].get(cid,{})
        retry=cid==resume_review and row.get("status")=="failed"
        if row.get("status") in ("approved","deferred") or (row.get("status")=="failed" and not retry):
            continue
        remaining=max_calls-(len(state["calls"])-start_calls)
        if remaining<=0 or sum(c["reserved_usd"] for c in state["calls"])>=budget:
            stop_reason="budget_or_call_limit"
            break
        before=len(state["calls"])
        previous_row=copy.deepcopy(row)
        generate(root,work,plan,budget=budget,max_calls=remaining,
                 input_price=prices[FLASH_MODEL][0],output_price=prices[FLASH_MODEL][1],
                 pro_input_price=prices[PRO_MODEL][0],pro_output_price=prices[PRO_MODEL][1],
                 mode="all",chunk_id=cid,retry_failed=retry,client=client)
        state=read(path) if path.exists() else state
        row=state["chunks"].get(cid,{})
        new_calls=state["calls"][before:]
        attempted.append({"chunk":cid,"status":row.get("status","pending"),"calls":len(new_calls)})
        if any(c.get("status")!="received" for c in new_calls):
            stop_reason="provider_failure"
            break
        if not new_calls and row==previous_row and row.get("status") not in ("approved","deferred"):
            stop_reason="budget_or_call_limit"
            break
        if row.get("status")=="failed":
            consecutive_failures+=1
            if consecutive_failures>=2:
                stop_reason="consecutive_content_failures"
                break
        elif row.get("status") in ("approved","deferred"):
            consecutive_failures=0
        else:
            stop_reason="budget_or_call_limit"
            break
    rows=[]
    for chunk in plan["chunks"]:
        row=state["chunks"].get(chunk["id"],{})
        status=row.get("status","pending")
        rows.append({"chunk":chunk["id"],"level":chunk["level"],"status":status,
                     "words":chunk["words"],"placed_words":sum(len(g["items"]) for g in row.get("placement",{}).get("groups",[])),
                     "deferred":row.get("placement",{}).get("deferred",[]),
                     "approved_words":sum(len(p["items"]) for p in row.get("packs",[])) if status=="approved" else 0,
                     "failure_phase":row.get("failure_phase"),"error":row.get("error"),
                     "issues":row.get("review",{}).get("issues",[])})
    result={"stop_reason":stop_reason,"attempted":attempted,"chunks":rows,
            "calls_this_run":len(state["calls"])-start_calls,
            "reserved_estimated_usd":round(sum(c["reserved_usd"] for c in state["calls"]),6),
            "approved_words":sum(r["approved_words"] for r in rows),
            "active_course_changed":False,"release_ready":False}
    # Persist the run report before the optional compiler step; never lose a
    # paid-run diagnostic when a candidate fails structural validation.
    atomic_write(work/"pilot_report.json",result)
    if any(r["status"]=="approved" for r in rows):
        if (work/"candidate_course").exists():
            result["stage_note"]="Existing candidate preserved; move it explicitly before staging a new assembly."
        else:
            try:
                result["assembly"]=assemble(root,work,plan,partial=True)
                result["stage"]=stage_all(root,work,plan)
            except (ValueError,OSError) as exc:
                result["stage_error"]=str(exc)[:500]
    atomic_write(work/"pilot_report.json",result)
    return result


def placement_report(root, plan, state):
    """Human-readable assignments and projected counts, not generated materials."""
    base=report(root)
    words={w:{"first_level":x["first_level"],"productive_first_level":x["productive_first_level"]}
           for w,x in base["headwords"].items()}
    assigned=[]
    deferred=[]
    unresolved=[]
    for chunk in plan["chunks"]:
        row=state["chunks"].get(chunk["id"],{})
        if "placement" not in row:
            unresolved.append({"chunk":chunk["id"],"words":chunk["words"],"status":row.get("status","pending")})
            continue
        obj=placement.validate(root,plan,chunk,row["placement"])
        deferred.extend(obj["deferred"])
        for group in obj["groups"]:
            level=group["level"]
            for item in group["items"]:
                w=item["expression"]
                assigned.append({**item,"level":level,"proposed_level":chunk["level"],
                                 "phase":group["phase"],"outcome_id":group["outcome_id"],
                                 "kind":chunk["kind"]})
                record=words.setdefault(w,{"first_level":level,"productive_first_level":None})
                if item["learning_target"]=="productive_target":
                    prev=record["productive_first_level"]
                    if prev is None or LEVELS.index(level)<LEVELS.index(prev):
                        record["productive_first_level"]=level
    levels={}
    for i,level in enumerate(LEVELS):
        scope=set(LEVELS[:i+1])
        total=sum(x["first_level"] in scope for x in words.values())
        active=sum(x["productive_first_level"] in scope for x in words.values())
        levels[level]={"projected_headwords":total,"projected_productive":active,
                       "target":base["levels"][level]["target"],
                       "remaining":max(0,base["levels"][level]["target"]-total)}
    return {"plan_digest":digest(plan),"levels":levels,"assigned":assigned,"deferred":deferred,
            "unresolved":unresolved,"placement_complete":not unresolved,
            "warning":"Proposed placements only; no generated or approved lesson material, no CEFR claim."}


def assemble(root, work, plan, *, partial=False):
    validate_plan(root, plan)
    state = read(work / "state.json")
    if state.get("plan_digest")!=digest(plan):
        raise ValueError("Checkpoint does not belong to this plan")
    # Do not accept approval without an independently recorded valid review.
    approved=[]
    deferred=[]
    for chunk in plan["chunks"]:
        row=state["chunks"].get(chunk["id"],{})
        if row.get("status") not in ("approved","deferred"):
            if not partial:
                raise ValueError("Incomplete review; rerun generation or explicitly use --partial")
            continue
        assignment=placement.validate(root,plan,chunk,row["placement"])
        deferred.extend(assignment["deferred"])
        if row["status"]=="deferred":
            if assignment["groups"]:
                raise ValueError("Deferred chunk contains placed targets")
            continue
        if not review_approved(row.get("review")):
            raise ValueError("Invalid saved approval")
        if row.get("reviewed_packs_digest")!=digest(row["packs"]):
            raise ValueError("Approval is not bound to the exact draft; a fresh explicit review is required")
        obj=raw_generated_packs(row["packs"])
        checked=normalize_response(root,plan,chunk,assignment,obj)
        if checked!=row["packs"]:
            raise ValueError("Saved canonical draft differs from reconstruction")
        approved.extend(checked)
    if not approved:
        raise ValueError("No approved packs")
    # Validate canonical uniqueness of all generated targets, then split at compiler limit.
    words = [i["expression"] for p in approved for i in p["items"]]
    if len(set(words)) != len(words):
        raise ValueError("Duplicate approved targets")
    destination = work / "batches"
    destination.mkdir(exist_ok=True)
    files = []
    for i in range(0, len(approved), 300):
        obj = {"schema_version": 1, "id": batch_id(plan) + "_" + letters(i // 300),
               "provenance": "original_project_draft", "packs": approved[i:i + 300]}
        batch.plan(root, obj)
        name = "batch_" + letters(i // 300) + ".json"
        atomic_write(destination / name, obj)
        files.append(name)
    result = {"plan_digest": digest(plan), "files": files, "approved_words": len(words),
              "approved_packs": len(approved), "planned_words": sum(len(c["words"]) for c in plan["chunks"]),
              "approved_new_headwords":sum("extends_sense_ids" not in i for p in approved for i in p["items"]),
              "approved_additional_senses":sum("extends_sense_ids" in i for p in approved for i in p["items"]),
              "deferred_words":len(deferred),"partial":partial,
              "note":"Draft only. Stage in isolated copy; no automatic apply."}
    atomic_write(work/"deferred.json",deferred)
    atomic_write(work / "assembly.json", result)
    return result


def stage_all(root, work, plan):
    """Compile the exact approved assembly in a new disposable course copy.

    No installation into the active package, even when all checks pass.
    """
    validate_plan(root, plan)
    assembly=read(work/"assembly.json")
    if assembly.get("plan_digest")!=digest(plan):
        raise ValueError("Assembly does not belong to this plan")
    # Reconstruct the assembly from checkpoint; never compile an edited batch.
    reconstructed=assemble(root,work,plan,partial=assembly["partial"])
    if reconstructed!=assembly:
        raise ValueError("Assembly changed; review the new report before staging")
    dest=work/"candidate_course"
    if dest.exists():
        raise ValueError("Candidate already exists; move it aside explicitly")
    with tempfile.TemporaryDirectory(prefix="stage-",dir=work) as temp:
        stage=Path(temp)/"course"
        shutil.copytree(root,stage,ignore=shutil.ignore_patterns("__pycache__",".DS_Store"))
        if fingerprint(stage)!=plan["course"]:
            raise ValueError("Course changed while copying")
        results=[]
        changed=set()
        for name in assembly["files"]:
            result=batch.run(stage,read(work/"batches"/name),apply=True)
            results.append(result)
            changed.update(result["changed_files"])
        if fingerprint(root)!=plan["course"]:
            raise ValueError("Active course changed while staging")
        after=report(stage)
        receipt={"plan_digest":digest(plan),"candidate":str(dest),
                 "new_headwords":sum(r["new_headwords"] for r in results),
                 "new_senses":sum(r["new_senses"] for r in results),
                 "changed_files":sorted(changed),"levels":after["levels"],
                 "b2_numeric_gate_met":after["b2_numeric_gate_met"],
                 "full_unittest_suite_run":False,"release_ready":False,
                 "note":"Compiler and structural validation passed in copy. Active course unchanged; full tests and human review still required."}
        os.replace(stage,dest)
    atomic_write(work/"stage_report.json",receipt)
    return receipt


def preview_draft(root,work,plan,prices,chunk_id):
    """Compile a saved unapproved draft for inspection, entirely offline.

    This is deliberately separate from reviewed assembly. Never changes the
    checkpoint, approval status, budget, or the active course.
    """
    validate_plan(root,plan)
    chunk=select_chunks(plan,chunk_id)[0]
    state=read(work/"state.json")
    if (state.get("plan_digest")!=digest(plan) or state.get("contract") not in
            (checkpoint_contract(plan,prices),checkpoint_contract(plan,prices,review_v1=True))):
        raise ValueError("Checkpoint contract mismatch")
    if any(c.get("status")=="reserved" for c in state["calls"]):
        raise ValueError("Unresolved reserved request")
    row=state["chunks"].get(chunk_id,{})
    if "placement" not in row or not row.get("packs"):
        raise ValueError("No complete generated draft to preview")
    if row.get("failure_phase")=="review_rejected" or (
            isinstance(row.get("review"),dict) and row["review"].get("approved") is False):
        raise ValueError("Explicitly rejected material requires editorial repair")
    packs=normalize_response(root,plan,chunk,row["placement"],raw_generated_packs(row["packs"]))
    if packs!=row["packs"]:
        raise ValueError("Saved canonical draft differs from reconstruction")
    draft_digest=digest(packs)
    dest=work/("editorial_preview_"+chunk_id)
    receipt_path=work/("preview_"+chunk_id+".json")
    if dest.exists():
        if not receipt_path.exists():
            raise ValueError("Preview exists without receipt; inspect or move it explicitly")
        receipt=read(receipt_path)
        if (receipt.get("plan_digest")!=digest(plan) or receipt.get("draft_digest")!=draft_digest
                or receipt.get("candidate_fingerprint")!=fingerprint(dest)
                or receipt.get("review_completed") is not False):
            raise ValueError("Existing preview does not match the saved draft; move it explicitly")
        return receipt
    if receipt_path.exists():
        raise ValueError("Preview receipt exists without candidate; inspect or move it explicitly")
    with tempfile.TemporaryDirectory(prefix="preview-",dir=work) as temp:
        stage=Path(temp)/"course"
        shutil.copytree(root,stage,ignore=shutil.ignore_patterns("__pycache__",".DS_Store"))
        if fingerprint(stage)!=plan["course"]:
            raise ValueError("Course changed while copying")
        compiled=batch.run(stage,{"schema_version":1,"id":batch_id(plan)+"_a",
                                   "provenance":"original_project_draft","packs":packs},apply=True)
        if fingerprint(root)!=plan["course"]:
            raise ValueError("Active course changed while staging")
        after=report(stage)
        receipt={"status":"editorial_preview","chunk":chunk_id,"plan_digest":digest(plan),
                 "draft_digest":draft_digest,"candidate":str(dest),
                 "candidate_fingerprint":fingerprint(stage),"paid_calls":0,
                 "reserved_estimated_usd":round(sum(c["reserved_usd"] for c in state["calls"]),6),
                 "new_headwords":compiled["new_headwords"],"new_senses":compiled["new_senses"],
                 "new_packs":compiled["new_packs"],"levels":after["levels"],
                 "deferred_words":len(row["placement"]["deferred"]),
                 "review_completed":False,"release_ready":False,"active_course_changed":False,
                 "note":"Unapproved editorial preview only. Compiler/structural checks passed; no Pro approval or release credit."}
        os.replace(stage,dest)
    atomic_write(receipt_path,receipt)
    return receipt


def finish_draft(root,work,plan,prices,revision,*,budget=None,client=None):
    """One explicit editorial recovery, at most one Pro review, then isolated staging.

    Without a budget this is entirely offline. No generation retries or
    publication, no implicit budget escalation, no overwriting a candidate.
    Caller holds the workspace lock.
    """
    validate_plan(root,plan)
    if (not isinstance(revision,dict) or set(revision)!={"chunk","plan_digest","placement_digest",
                                                         "source_response_digest","response"}
            or not isinstance(revision["chunk"],str)
            or revision["plan_digest"]!=digest(plan)):
        raise ValueError("Revision belongs to another plan or chunk")
    cid=revision["chunk"]
    chunk=select_chunks(plan,cid)[0]
    state=read(work/"state.json")
    if state.get("plan_digest")!=digest(plan) or state.get("contract")!=checkpoint_contract(plan,prices):
        raise ValueError("Checkpoint contract mismatch")
    if any(c.get("status")=="reserved" for c in state["calls"]):
        raise ValueError("Unresolved reserved request")
    row=state["chunks"].get(cid,{})
    if "placement" not in row or digest(row["placement"])!=revision["placement_digest"]:
        raise ValueError("Placement changed since editorial revision")
    result={"chunk":cid,"paid_calls":0,"active_course_changed":False}
    if row.get("status")=="approved":
        expected=normalize_response(root,plan,chunk,row["placement"],copy.deepcopy(revision["response"]))
        if expected!=row["packs"] or row.get("reviewed_packs_digest")!=digest(expected):
            raise ValueError("An approved draft is different; do not overwrite it")
    else:
        expected=None
        if "placement" in row:
            expected=normalize_response(root,plan,chunk,row["placement"],copy.deepcopy(revision["response"]))
        if row.get("status")=="failed" and row.get("failure_phase")=="review_rejected" and expected==row.get("packs"):
            return {**result,"status":"review_rejected","issues":row["review"]["issues"],
                    "note":"Unchanged rejected draft; no repeat charge."}
        if row.get("status")=="awaiting_review" and expected==row.get("packs"):
            result["preflight"]=preflight_generated_packs(root,plan,chunk,row["placement"],expected)
        else:
            result["repair"]=repair_generation(root,work,plan,prices,revision)
        if budget is None:
            return {**result,"status":"awaiting_review","note":"Offline compile passed; no API request."}
        run=generate(root,work,plan,budget=budget,max_calls=1,
                     input_price=prices[FLASH_MODEL][0],output_price=prices[FLASH_MODEL][1],
                     pro_input_price=prices[PRO_MODEL][0],pro_output_price=prices[PRO_MODEL][1],
                     mode="generate",chunk_id=cid,client=client)
        result["paid_calls"]=run["calls_this_run"]
        result["run"]=run
        state=read(work/"state.json")
        row=state["chunks"][cid]
        if row.get("status")!="approved":
            return {**result,"status":row["status"],"error":row.get("error"),
                    "issues":row.get("review",{}).get("issues",[]),
                    "note":"No further request or installation; draft and diagnostics retained."}
    if (work/"candidate_course").exists():
        # Never destroy or silently certify a pre-existing candidate.
        return {**result,"status":"approved","note":"Candidate directory already exists; inspect existing stage_report.json."}
    result["assembly"]=assemble(root,work,plan,partial=True)
    result["stage"]=stage_all(root,work,plan)
    return {**result,"status":"staged","note":"Isolated draft candidate only; active course unchanged."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--work", type=Path, required=True, help="Workspace outside repository")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--ngsl", type=Path, help="Optional ranked NGSL CSV; EFLLex alone is supported")
    p.add_argument("--efllex", type=Path, required=True)
    p.add_argument("--through", choices=LEVELS, default="C1")
    p.add_argument("--from-level", choices=LEVELS, default="A0")
    p.add_argument("--per-level-limit", type=int, help="Maximum new targets per level for pilot")
    p.add_argument("--size", type=int, default=16)
    p.add_argument("--extension-limit",type=int,default=0,help="Optional additional-sense candidates from existing headwords")
    p.add_argument("--limit", type=int, help="Optional total word cap for pilot")
    p.add_argument("--word-column", default="word")
    p.add_argument("--rank-column", default="rank")
    for command in ("place","generate","quote-place","upgrade-place","upgrade-review","repair-generation","finish-draft","preview","run-pilot"):
        g=sub.add_parser(command)
        if command in ("place","generate","quote-place","preview"):
            g.add_argument("--chunk",required=command=="preview",help="Exact chunk ID; preserve full plan and cumulative workspace budget")
        if command in ("repair-generation","finish-draft"):
            g.add_argument("--input",required=True,type=Path,help="Local editorial revision JSON")
        if command=="finish-draft":
            g.add_argument("--budget-usd",type=float,help="Optional cumulative budget; omit for entirely offline preflight")
        if command=="run-pilot":
            g.add_argument("--resume-review",help="Explicitly resume one saved interrupted review first")
        if command in ("place","generate","run-pilot"):
            g.add_argument("--budget-usd",required=True,type=float,help="Cumulative estimated budget for workspace")
            g.add_argument("--max-calls",required=True,type=int,help="Maximum paid requests this invocation")
            if command!="run-pilot":
                g.add_argument("--retry-failed",action="store_true")
        g.add_argument("--input-price",type=float,default=INPUT_PRICE,help="Flash uncached input USD / 1M tokens")
        g.add_argument("--output-price",type=float,default=OUTPUT_PRICE,help="Flash output USD / 1M tokens")
        g.add_argument("--pro-input-price",type=float,default=PRO_INPUT_PRICE,help="Pro uncached input USD / 1M tokens")
        g.add_argument("--pro-output-price",type=float,default=PRO_OUTPUT_PRICE,help="Pro output USD / 1M tokens")
    a = sub.add_parser("assemble")
    a.add_argument("--partial", action="store_true")
    sub.add_parser("stage")
    args = parser.parse_args()
    root, work = args.root.resolve(), args.work.resolve()
    if work.is_relative_to(root.parent):
        parser.error("Workspace must be outside repository")
    work.mkdir(parents=True, exist_ok=True)
    with lock(work):
        plan_path = work / "plan.json"
        if args.command == "plan":
            if plan_path.exists():
                parser.error("Plan already exists; choose a fresh workspace")
            plan = make_plan(root, args.ngsl, args.efllex, through=args.through, size=args.size,
                             limit=args.limit, from_level=args.from_level, per_level_limit=args.per_level_limit,
                             extension_limit=args.extension_limit,
                             word_column=args.word_column, rank_column=args.rank_column)
            atomic_write(plan_path, plan)
            result = {"levels": plan["summary"], "chunks": len(plan["chunks"]),
                      "efllex_import":plan["sources"]["efllex_import"],
                      "selection_diagnostics":plan["selection_diagnostics"],
                      "extension_candidates":plan["extension_candidates"],
                      "max_initial_calls": 3 * len(plan["chunks"]), "paid_calls": 0}
        else:
            plan = read(plan_path)
            if args.command in ("place","generate"):
                result = generate(root, work, plan, budget=args.budget_usd, max_calls=args.max_calls,
                                  input_price=args.input_price, output_price=args.output_price,
                                  pro_input_price=args.pro_input_price,pro_output_price=args.pro_output_price,
                                  retry_failed=args.retry_failed,mode=args.command,chunk_id=args.chunk)
            elif args.command=="run-pilot":
                result=run_pilot(root,work,plan,tariffs(args.input_price,args.output_price,
                                                      args.pro_input_price,args.pro_output_price),
                                 budget=args.budget_usd,max_calls=args.max_calls,resume_review=args.resume_review)
            elif args.command=="finish-draft":
                result=finish_draft(root,work,plan,tariffs(args.input_price,args.output_price,
                                                         args.pro_input_price,args.pro_output_price),read(args.input),
                                    budget=args.budget_usd)
            elif args.command=="repair-generation":
                result=repair_generation(root,work,plan,tariffs(args.input_price,args.output_price,
                                                                  args.pro_input_price,args.pro_output_price),read(args.input))
            elif args.command=="preview":
                result=preview_draft(root,work,plan,tariffs(args.input_price,args.output_price,
                                                         args.pro_input_price,args.pro_output_price),args.chunk)
            elif args.command=="upgrade-review":
                result=upgrade_review(root,work,plan,tariffs(args.input_price,args.output_price,
                                                           args.pro_input_price,args.pro_output_price))
            elif args.command=="upgrade-place":
                result=upgrade_place(root,work,plan,tariffs(args.input_price,args.output_price,
                                                            args.pro_input_price,args.pro_output_price))
            elif args.command=="quote-place":
                validate_plan(root,plan)
                prices=tariffs(args.input_price,args.output_price,args.pro_input_price,args.pro_output_price)
                state=read(work/"state.json") if (work/"state.json").exists() else {"calls":[],"chunks":{}}
                reserved=sum(c["reserved_usd"] for c in state["calls"])
                quotes=[request_estimate(request_body(placement.WIRE_SYSTEM,
                          canonical_json(placement.wire_context(placement.context(root,plan,c))[0]),"placement"),prices)
                        for c in select_chunks(plan,args.chunk) if "placement" not in state["chunks"].get(c["id"],{})]
                result={"routing":ROUTING["placement"],"selected_chunks":[c["id"] for c in select_chunks(plan,args.chunk)],
                        "remaining_chunks":len(quotes),
                        "previous_reserve_usd":round(reserved,6),
                        "remaining_placement_reserve_usd":round(sum(quotes),6),
                        "suggested_budget_usd":math.ceil((reserved+sum(quotes))*100)/100,
                        "paid_calls":0,"note":"Cumulative estimate including previous reserves, not invoice."}
            elif args.command == "assemble":
                result = assemble(root, work, plan, partial=args.partial)
            else:
                result = stage_all(root, work, plan)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
