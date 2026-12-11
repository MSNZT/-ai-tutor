"""Draft skill cases: public prompts and distinct private scoring and role context."""
import hashlib
import json
import unicodedata

def normalized(s):
    return " ".join(unicodedata.normalize("NFKC",s).casefold().split())

DOMAINS = {"reading", "writing", "speaking", "pragmatics", "integration"}
MODALITIES = {"text": "text_practice", "speech": "speech_practice", "audio_to_text": "audio_comprehension_practice"}
CONTEXT = {"none": "text_ready", "interlocutor_policy": "requires_speech_runtime", "audio_script": "awaiting_audio_asset"}
TASK_FIELDS = {"id", "sequence", "modality", "prompt", "assistance", "evidence_candidate", "availability"}
DIMENSIONS = {
    "reading": ["comprehension", "source_fidelity"],
    "writing": ["task_fulfilment", "organisation", "language_control", "register"],
    "speaking": ["task_fulfilment", "language_control", "coherence", "interaction", "intelligibility"],
    "pragmatics": ["appropriateness", "source_fidelity", "interaction_or_mediation"],
    "integration": ["task_fulfilment", "source_fidelity", "organisation", "modality_evidence"],
}
def nonempty(x):
    return isinstance(x, str) and bool(x.strip())

def check_skill(payload, objectives):
    errors = []
    oid = payload["objective_ids"][0]
    domain, context = payload["domain"], payload["context_kind"]
    if len(payload["objective_ids"]) != 1 or oid not in objectives or "group_id" not in objectives[oid] or domain not in DOMAINS or objectives[oid]["domain"] != domain:
        errors.append("invalid skill outcome/domain")
    if context not in CONTEXT or not nonempty(payload["stimulus"]):
        errors.append("invalid skill case context")
    allowed = {"schema_version","id","revision","kind","level","language","instruction_language",
               "objective_ids","prerequisites","title","instructions","domain","stimulus","context_kind",
               "tasks","provenance","review_status","limits"}
    if set(payload) != allowed:
        errors.append("invalid skill public fields (private data forbidden)")
    tasks = payload["tasks"]
    if not isinstance(tasks, list) or len(tasks) not in ((2,3) if context!="audio_script" else (2,)):
        return errors + ["invalid skill case practice count"]
    for i, t in enumerate(tasks, 1):
        transfer=i==3
        if set(t) != (TASK_FIELDS|{"stimulus"} if transfer else TASK_FIELDS):
            errors.append("invalid skill public task fields")
            continue
        if transfer and ((t["modality"],context) not in (("text","none"),("speech","interlocutor_policy")) or not nonempty(t["stimulus"]) or normalized(t["stimulus"])==normalized(payload["stimulus"])):
            errors.append("invalid skill transfer context")
        if t["id"] != f"task.{oid}.case.{i}" or t["sequence"] != i or not nonempty(t["prompt"]):
            errors.append("invalid skill task identity")
        if t["modality"] not in MODALITIES or t["evidence_candidate"] != MODALITIES.get(t["modality"]) or t["assistance"] != ("none" if transfer else "allowed_recorded") or t["availability"] != CONTEXT.get(context):
            errors.append("invalid skill modality/evidence/availability")
        if t["modality"] == "audio_to_text" and context != "audio_script":
            errors.append("audio task lacks private audio script")
        if t["modality"] == "speech" and context == "none":
            errors.append("speech task lacks runtime context")
        if domain == "speaking" and t["modality"] != "speech":
            errors.append("speaking requires speech")
    return errors

def check_skill_keys(root, entries, read, tasks, contexts, levels, transfer_contexts=None):
    transfer_contexts=transfer_contexts or {}
    seen_transfer=set()
    errors, keyed, seen_contexts, seen_levels = [], set(), set(), set()
    for entry in entries:
        level = entry["level"]
        if level in seen_levels or level not in levels:
            errors.append("duplicate/invalid skill scorer level")
        seen_levels.add(level)
        raw = read(root, entry["path"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
            errors.append("skill scorer hash mismatch")
        data = json.loads(raw)
        if data["schema_version"] != 1 or data["level"] != level:
            errors.append("invalid skill scorer schema")
        for key in data["keys"]:
            tid = key["task_id"]
            expected = tasks.get(tid)
            if set(key) != {"task_id","material_id","revision","outcome_id","criterion","rubric_dimensions","status"} or tid in keyed or expected is None or expected[:4] != (key["material_id"],key["revision"],key["outcome_id"],level):
                errors.append(f"invalid/duplicate skill scorer link: {tid}")
            elif key["rubric_dimensions"] != DIMENSIONS[expected[4]]:
                errors.append(f"invalid skill rubric dimensions: {tid}")
            if not nonempty(key["criterion"]) or key["status"] != "draft":
                errors.append(f"invalid skill criterion: {tid}")
            keyed.add(tid)
        if set(data) not in ({"schema_version","level","keys","contexts"},{"schema_version","level","keys","contexts","task_contexts"}):
            errors.append("invalid skill scorer payload fields")
        for ctx in data.get("task_contexts",[]):
            tid=ctx["task_id"]
            if set(ctx)!={"task_id","material_id","revision","kind","content","status"} or tid in seen_transfer or transfer_contexts.get(tid)!=(ctx["material_id"],ctx["revision"],ctx["kind"],level) or not nonempty(ctx["content"]) or ctx["status"]!="draft":
                errors.append(f"invalid/duplicate private task role: {tid}")
            seen_transfer.add(tid)
        for ctx in data["contexts"]:
            mid = ctx["material_id"]
            if set(ctx) != {"material_id","revision","kind","content","status"} or mid in seen_contexts or contexts.get(mid) != (ctx["revision"],ctx["kind"],level) or not nonempty(ctx["content"]) or ctx["status"] != "draft":
                errors.append(f"invalid/duplicate private skill context: {mid}")
            seen_contexts.add(mid)
    if keyed != set(tasks):
        errors.append("missing/unknown skill scoring keys")
    if seen_transfer != set(transfer_contexts):
        errors.append("missing/unknown private task roles")
    if seen_contexts != set(contexts):
        errors.append("missing/unknown private skill contexts")
    return errors
