"""Strict payload validation for supported portable material formats."""
if __package__:
    from .lexical_schema import check_lexical
    from .skill_schema import check_skill
    from .audio_schema import check_audio
else:
    from lexical_schema import check_lexical
    from skill_schema import check_skill
    from audio_schema import check_audio

TEXT_STEPS = {"meaning", "form", "contrast", "pitfall", "register"}
STEP_TYPES = TEXT_STEPS | {"example"}
REVIEW = {"draft", "reviewed"}

def nonempty(value):
    return isinstance(value, str) and bool(value.strip())

def strings(value, allow_empty=False):
    return (isinstance(value, list) and (allow_empty or bool(value))
            and all(nonempty(x) for x in value) and len(value) == len(set(value)))

def check_material(payload, entry, objectives):
    errors = []
    iid = entry["id"]
    def require(condition, message):
        if not condition:
            errors.append(f"{iid}: {message}")
    require(isinstance(payload, dict), "material must be an object")
    if errors:
        return errors
    require(payload.get("schema_version") == 1, "unsupported material schema")
    for key in ("id", "revision", "kind", "objective_ids", "review_status"):
        require(key in payload and payload[key] == entry.get(key), f"payload/index mismatch: {key}")
    require(type(payload.get("revision")) is int and payload["revision"] > 0, "invalid revision")
    require(payload.get("review_status") in REVIEW, "invalid review status")
    require(payload.get("language") == "en" and payload.get("instruction_language") == "ru", "invalid language")
    require(nonempty(payload.get("title")) and nonempty(payload.get("instructions")), "missing title/instructions")
    links = payload.get("objective_ids")
    require(strings(links) and all(oid in objectives for oid in links), "invalid objective links")
    if isinstance(links, list):
        require(all(oid in objectives and objectives[oid]["level"] == payload.get("level") for oid in links),
                "objective level mismatch")
    prior = payload.get("prerequisites")
    require(strings(prior, True) and all(oid in objectives and "group_id" in objectives[oid] for oid in prior),
            "invalid material prerequisites")
    candidates = payload.get("candidate_outcome_ids", [])
    require(strings(candidates, True) and all(oid in objectives and "group_id" in objectives[oid] for oid in candidates),
            "invalid candidate outcomes")
    if isinstance(candidates, list) and isinstance(links, list):
        require(all(oid in objectives and objectives[oid].get("group_id") in links for oid in candidates),
                "candidate outside linked group")
    require(payload.get("kind") in {"explanation", "grammar_unit", "lexical_unit", "skill_case", "audio_unit"}, "unsupported material kind (implement schema before importing)")
    if payload.get("kind") == "grammar_unit":
        require(isinstance(links, list) and len(links) == 1 and links[0] in objectives and objectives[links[0]].get("domain") == "grammar" and "group_id" in objectives[links[0]], "grammar unit must target one atomic grammar outcome")
        errors.extend(check_tasks(payload))
    if payload.get("kind") == "lexical_unit":
        errors.extend(check_lexical(payload, objectives))
        require(isinstance(payload.get("provenance"), dict) and nonempty(payload.get("limits")), "missing provenance/limits")
        return errors
    if payload.get("kind") == "skill_case":
        errors.extend(check_skill(payload, objectives))
        require(isinstance(payload.get("provenance"), dict) and nonempty(payload.get("limits")), "missing provenance/limits")
        return errors
    if payload.get("kind") == "audio_unit":
        errors.extend(check_audio(payload, objectives))
        require(isinstance(payload.get("provenance"), dict) and nonempty(payload.get("limits")), "missing provenance/limits")
        return errors
    steps = payload.get("steps")
    require(isinstance(steps, list) and bool(steps), "missing teaching steps")
    if isinstance(steps, list):
        kinds = set()
        for step in steps:
            if not isinstance(step, dict) or step.get("type") not in STEP_TYPES:
                require(False, "invalid explanation step")
                continue
            kind = step["type"]
            kinds.add(kind)
            if kind == "example":
                require(set(step) == {"type", "examples"} and strings(step.get("examples")), "invalid example step")
            else:
                require(set(step) == {"type", "text"} and nonempty(step.get("text")), "invalid text step")
        require({"meaning", "example", "pitfall"} <= kinds, "explanation lacks meaning/example/pitfall")
    refs = payload.get("reference_cards", [])
    require(isinstance(refs, list) and all(isinstance(r, dict) and set(r) == {"id", "text"}
            and nonempty(r["id"]) and nonempty(r["text"]) for r in refs), "invalid reference cards")
    require(isinstance(payload.get("provenance"), dict) and nonempty(payload.get("limits")), "missing provenance/limits")
    return errors

PHASES = {"controlled": ("allowed_recorded", "controlled_production"),
          "contrast": ("none", "novel_transfer"),
          "transfer": ("none", "novel_transfer"),
          "application": ("none", "novel_transfer"),
          "retention": ("none", "delayed_recall")}
FORMATS = {"cloze", "correction", "selection_text", "transformation", "translation", "reorder_text", "free_response"}
TASK_FIELDS = {"id", "phase", "format", "modality", "prompt", "assistance", "evidence_candidate"}

def check_tasks(payload):
    errors = []
    tasks = payload.get("tasks")
    if not isinstance(tasks, list) or len(tasks) not in (3, 5):
        return ["grammar unit requires three core or five expanded practice tasks"]
    phases, ids, prompts = set(), set(), set()
    for t in tasks:
        if not isinstance(t, dict) or set(t) != TASK_FIELDS:
            errors.append("invalid public task fields (no scoring data allowed)")
            continue
        phase = t["phase"]
        if phase not in PHASES or phase in phases:
            errors.append("invalid/duplicate phase")
        else:
            if (t["assistance"], t["evidence_candidate"]) != PHASES[phase]:
                errors.append("incorrect assistance/evidence policy")
            phases.add(phase)
        if not nonempty(t["id"]) or t["id"] in ids:
            errors.append("duplicate/invalid task ID")
        ids.add(t["id"])
        if not nonempty(t["prompt"]) or t["prompt"] in prompts:
            errors.append("duplicate/invalid prompt")
        prompts.add(t["prompt"])
        if t["format"] not in FORMATS or t["modality"] != "text":
            errors.append("unsupported grammar task format/modality")
    expected = ["controlled", "contrast", "transfer", "application", "retention"] if len(tasks) == 5 else ["controlled", "transfer", "retention"]
    if phases != set(expected) or [t.get("phase") for t in tasks if isinstance(t, dict)] != expected:
        errors.append("missing or out-of-order task phase")
    return errors
