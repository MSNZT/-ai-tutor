"""Draft diagnostic forms, independent from training material and scorer keys."""
import hashlib
import json

MODES = {
    "text": ["written_response"],
    "hear": ["reviewed_audio","playback_log","written_response"],
    "say": ["speech_recording","acoustic_or_human_review"],
    "hear_say": ["reviewed_audio","playback_log","speech_recording","acoustic_or_human_review"],
    "dialogue": ["speech_recording","turn_history","acoustic_or_human_review"],
    "dialogue_write": ["speech_recording","turn_history","acoustic_or_human_review","written_response"],
}
DIMENSIONS = {
    "grammar":["target_form","meaning"], "lexis":["target_sense","appropriateness"],
    "reading":["comprehension","source_fidelity"], "writing":["task_fulfilment","organisation","language_control","register"],
    "listening":["comprehension","source_fidelity"], "speaking":["task_fulfilment","language_control","coherence","interaction","intelligibility"],
    "phonology":["target_acoustic_feature","intelligibility"], "pragmatics":["appropriateness","source_fidelity","interaction_or_mediation"],
    "integration":["task_fulfilment","source_fidelity","modality_evidence"],
}
FORM_FIELDS = {"schema_version","id","revision","kind","level","variant","objective_ids","review_status","instructions","tasks","provenance","calibration_status"}
TASK_FIELDS = {"id","domain","outcome_id","modality","stimulus","prompt","requirements","clip_id","assistance","availability"}
KEY_FIELDS = {"task_id","outcome_id","criterion","dimensions","segments","role","status"}

def nonempty(x):
    return isinstance(x,str) and bool(x.strip())

def check_assessments(root, manifest, objectives, read, levels):
    errors, seen_forms, seen_tasks, seen_outcomes, seen_keys = [], set(), set(), set(), set()
    signatures = set()
    # Exact stimulus/prompt reuse is detectable; semantic similarity requires reviewer judgment.
    training_signatures = set()
    for entry in manifest["materials"]:
        payload = json.loads(read(root,entry["path"]).read_text(encoding="utf-8"))
        for t in payload.get("tasks",[]):
            if payload.get("stimulus"):
                training_signatures.add((payload["stimulus"].strip(),t["prompt"].strip()))
    key_index = {}
    for entry in manifest.get("assessment_scoring",[]):
        aid = entry["assessment_id"]
        if aid in key_index:
            errors.append("duplicate assessment scorer index")
        key_index[aid] = entry
    for entry in manifest["assessments"]:
        aid = entry["id"]
        raw = read(root,entry["path"]).read_bytes()
        form = json.loads(raw)
        level, variant = form["level"],form["variant"]
        prefix = level.lower()+variant.lower()
        if set(form) != FORM_FIELDS or form["schema_version"] != 1 or form["kind"] != "diagnostic_form":
            errors.append(f"invalid assessment public fields: {aid}")
        if level not in levels or variant not in ("A","B") or aid != f"assessment.en.{level.lower()}.{variant.lower()}" or aid in seen_forms:
            errors.append(f"invalid/duplicate assessment form: {aid}")
        seen_forms.add(aid)
        if any(form.get(k)!=entry.get(k) for k in ("id","revision","kind","objective_ids","review_status")) or form["review_status"]!="draft" or form["calibration_status"]!="not_calibrated":
            errors.append(f"assessment index/status mismatch: {aid}")
        if not nonempty(form["instructions"]):
            errors.append(f"missing assessment instructions: {aid}")
        tasks, domains, linked = {}, set(), []
        for t in form["tasks"]:
            if set(t) != TASK_FIELDS:
                errors.append(f"invalid assessment public task fields: {aid}")
                continue
            tid, oid, domain, mode = t["id"],t["outcome_id"],t["domain"],t["modality"]
            target = objectives.get(oid,{})
            if tid in seen_tasks or tid != f"exam.{prefix}.{domain}" or oid in seen_outcomes or domain in domains or domain not in DIMENSIONS or target.get("level")!=level or target.get("domain")!=domain or "group_id" not in target:
                errors.append(f"invalid assessment task/outcome link: {tid}")
            seen_tasks.add(tid)
            seen_outcomes.add(oid)
            domains.add(domain)
            linked.append(oid)
            tasks[tid] = t
            if mode not in MODES or t["requirements"]!=MODES.get(mode) or t["assistance"]!="none" or not nonempty(t["prompt"]) or not isinstance(t["stimulus"],str):
                errors.append(f"invalid assessment modality or assistance: {tid}")
            cid = f"clip.exam.{prefix}.{domain}" if mode in ("hear","hear_say") else None
            if t["clip_id"]!=cid or t["availability"]!=("awaiting_reviewed_audio" if cid else "draft_text" if mode=="text" else "requires_speech_runtime"):
                errors.append(f"invalid assessment availability: {tid}")
            if domain=="listening" and mode not in ("hear","hear_say") or domain in ("speaking","phonology") and mode=="text":
                errors.append(f"invalid assessment domain modality: {tid}")
            sig = (t["stimulus"].strip(),t["prompt"].strip())
            if sig[0] and (sig in signatures or sig in training_signatures):
                errors.append(f"reused assessment stimulus/prompt: {tid}")
            if sig[0]:
                signatures.add(sig)
        if domains!=set(DIMENSIONS) or len(form["tasks"])!=9 or linked!=form["objective_ids"]:
            errors.append(f"incomplete assessment domain coverage: {aid}")
        scorer = key_index.get(aid)
        if scorer is None:
            errors.append(f"missing assessment scorer: {aid}")
            continue
        key_raw = read(root,scorer["path"]).read_bytes()
        if hashlib.sha256(key_raw).hexdigest()!=scorer["sha256"]:
            errors.append(f"assessment scorer hash mismatch: {aid}")
        private = json.loads(key_raw)
        if set(private)!={"schema_version","assessment_id","revision","keys"} or private["schema_version"]!=1 or private["assessment_id"]!=aid or private["revision"]!=form["revision"]:
            errors.append(f"assessment scorer identity mismatch: {aid}")
        for k in private["keys"]:
            tid = k["task_id"]
            t = tasks.get(tid)
            if set(k)!=KEY_FIELDS or t is None or tid in seen_keys:
                errors.append(f"invalid/duplicate assessment key: {tid}")
                continue
            seen_keys.add(tid)
            if k["outcome_id"]!=t["outcome_id"] or k["dimensions"]!=DIMENSIONS[t["domain"]] or k["status"]!="draft" or not nonempty(k["criterion"]):
                errors.append(f"invalid assessment criterion: {tid}")
            segments = k["segments"]
            if not isinstance(segments,list) or bool(segments)!=bool(t["clip_id"]) or any(not isinstance(s,dict) or set(s)!={"speaker","text","direction"} or not all(nonempty(v) for v in s.values()) for s in segments):
                errors.append(f"invalid assessment audio script: {tid}")
            if (t["modality"] in ("dialogue","dialogue_write") and not nonempty(k["role"])) or (t["modality"] not in ("dialogue","dialogue_write") and k["role"] is not None):
                errors.append(f"invalid assessment role: {tid}")
    if seen_forms!=set(key_index) or seen_tasks!=seen_keys:
        errors.append("missing/unknown assessment forms or keys")
    if manifest.get("assessment_scoring") is not None and seen_forms!={f"assessment.en.{l.lower()}.{v}" for l in levels for v in ("a","b")}:
        errors.append("missing/unknown A/B assessment form")
    return errors
