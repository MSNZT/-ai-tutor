"""Strict payload validation for supported portable material formats."""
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
    require(payload.get("kind") == "explanation", "unsupported material kind (implement schema before importing)")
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
