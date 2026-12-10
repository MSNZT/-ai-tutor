"""Audio practice draft: explicit evidence modality and private recording scripts."""
import hashlib
import json

DOMAINS = {"listening", "phonology"}
MODES = {
    "hear": ("audio_comprehension_practice", ["audio_playback"]),
    "say": ("speech_practice", ["speech_capture", "acoustic_or_human_review"]),
    "hear_say": ("audio_and_speech_practice", ["audio_playback", "speech_capture", "acoustic_or_human_review"]),
}
TASK_FIELDS = {"id","sequence","modality","prompt","clip_id","requirements","assistance","evidence_candidate","availability"}
UNIT_FIELDS = {"schema_version","id","revision","kind","level","language","instruction_language",
               "objective_ids","prerequisites","title","instructions","domain","tasks","provenance","review_status","limits"}

def nonempty(x):
    return isinstance(x, str) and bool(x.strip())

def check_audio(payload, objectives):
    errors = []
    oid = payload["objective_ids"][0]
    domain = payload["domain"]
    if len(payload["objective_ids"]) != 1 or oid not in objectives or "group_id" not in objectives[oid] or domain not in DOMAINS or objectives[oid]["domain"] != domain:
        errors.append("invalid audio outcome/domain")
    if set(payload) != UNIT_FIELDS:
        errors.append("invalid audio public fields (private script forbidden)")
    tasks = payload["tasks"]
    if not isinstance(tasks, list) or len(tasks) != 2:
        return errors + ["audio unit requires two practice tasks"]
    for i, t in enumerate(tasks, 1):
        if set(t) != TASK_FIELDS:
            errors.append("invalid audio public task fields")
            continue
        mode = t["modality"]
        if mode not in MODES:
            errors.append("invalid audio modality")
            continue
        evidence, requirements = MODES[mode]
        expected_clip = None if mode == "say" else f"clip.{oid}.{i}"
        if t["id"] != f"task.{oid}.audio.{i}" or type(t["sequence"]) is not int or t["sequence"] != i or not nonempty(t["prompt"]):
            errors.append("invalid audio task identity")
        if t["clip_id"] != expected_clip or t["requirements"] != requirements or t["evidence_candidate"] != evidence or t["assistance"] != "allowed_recorded":
            errors.append("invalid audio modality/evidence requirements")
        if t["availability"] != ("awaiting_reviewed_audio" if expected_clip else "requires_speech_runtime"):
            errors.append("audio draft cannot claim ready assets")
        if domain == "listening" and mode == "say":
            errors.append("listening requires audio input")
    if tasks[0].get("prompt") == tasks[1].get("prompt"):
        errors.append("duplicate audio prompts")
    return errors

def check_audio_keys(root, entries, read, tasks, clips, levels):
    errors, keyed, seen_clips, seen_levels = [], set(), set(), set()
    for entry in entries:
        level = entry["level"]
        if level in seen_levels or level not in levels:
            errors.append("duplicate/invalid audio scorer level")
        seen_levels.add(level)
        raw = read(root, entry["path"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
            errors.append("audio scorer hash mismatch")
        data = json.loads(raw)
        if data["schema_version"] != 1 or data["level"] != level:
            errors.append("invalid audio scorer schema")
        for key in data["keys"]:
            tid = key["task_id"]
            if set(key) != {"task_id","material_id","revision","outcome_id","criterion","status"} or tid in keyed or tasks.get(tid) != (key["material_id"],key["revision"],key["outcome_id"],level):
                errors.append(f"invalid/duplicate audio scorer link: {tid}")
            if not nonempty(key["criterion"]) or key["status"] != "draft":
                errors.append(f"invalid audio criterion: {tid}")
            keyed.add(tid)
        for script in data["scripts"]:
            cid = script["clip_id"]
            if set(script) != {"clip_id","task_id","segments","status"} or cid in seen_clips or clips.get(cid) != (script["task_id"],level) or script["status"] != "script_only":
                errors.append(f"invalid/duplicate audio script link: {cid}")
            segments = script["segments"]
            if not isinstance(segments, list) or not segments or any(not isinstance(s, dict) or set(s) != {"speaker","text","direction"} or not all(nonempty(v) for v in s.values()) for s in segments):
                errors.append(f"invalid audio segments: {cid}")
            seen_clips.add(cid)
    if keyed != set(tasks):
        errors.append("missing/unknown audio scoring keys")
    if seen_clips != set(clips):
        errors.append("missing/unknown audio scripts")
    return errors
