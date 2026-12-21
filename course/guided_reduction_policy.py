"""Authored permissions for shortening redundant formative practice.

The policy is optional: no declared permission means no adaptive reduction.
It never grants mastery, changes teaching order, or replaces an assessment.
"""
import json


def _key(value):
    if (not isinstance(value, list) or len(value) != 2
            or any(not isinstance(part, str) or not part.strip() for part in value)):
        raise ValueError("Invalid reduction step reference")
    return tuple(value)


def _keys(values):
    if not isinstance(values, list):
        raise ValueError("Invalid reduction source list")
    result = tuple(_key(value) for value in values)
    if len(set(result)) != len(result):
        raise ValueError("Duplicate reduction source")
    return result


def load_policy(root):
    path = root / "authoring" / "lessons" / "reduction_policy.json"
    if not path.is_file():
        return {}
    data = json.loads(path.read_bytes())
    if (not isinstance(data, dict) or set(data) != {"schema_version", "rules"}
            or type(data["schema_version"]) is not int or data["schema_version"] != 1
            or not isinstance(data["rules"], list)):
        raise ValueError("Invalid guided reduction policy")
    rules = {}
    for row in data["rules"]:
        if not isinstance(row, dict) or set(row) != {"target", "sources", "required"}:
            raise ValueError("Invalid guided reduction rule")
        target = _key(row["target"])
        sources, required = _keys(row["sources"]), _keys(row["required"])
        if (target in rules or target in sources or len(sources) < 2
                or not set(required) <= set(sources)):
            raise ValueError("Invalid or duplicate guided reduction rule")
        rules[target] = sources, required
    return rules


def eligible_target(plan, step, binding):
    return (step["kind"] in ("recall", "respond") and binding is not None
            and binding.evidence == "application" and binding.mode == "spoken_production"
            and not binding.context and not step.get("reply") and not step.get("composition")
            and not plan.reply_corrections.get(step["id"]))


def _variants(binding):
    return {frozenset(skills) for skills in binding.variants.values() if skills}


def plan_chain(plan):
    result = {}
    while plan is not None:
        result[plan.route_id] = plan
        plan = plan.previous
    return result


def validate_policy(rules, plans, bindings):
    """Reject unknown, future, unrelated, or pedagogically unsafe references."""
    by_route = {plan.route_id: plan for plan in plans}
    for (rid, sid), (sources, _) in rules.items():
        plan = by_route.get(rid)
        target = bindings.get(rid, {}).get(sid)
        if (plan is None or sid not in plan.steps
                or not eligible_target(plan, plan.steps[sid][1], target)):
            raise ValueError(f"Invalid reduction target: {rid}/{sid}")
        prior_plans = plan_chain(plan)
        order = {step_id: i for i, step_id in enumerate(plan.steps)}
        for source_route, source_step in sources:
            previous = prior_plans.get(source_route)
            source = bindings.get(source_route, {}).get(source_step)
            if (previous is None or source_step not in previous.steps
                    or source_route == rid and order[source_step] >= order[sid]
                    or source is None or source.mode != target.mode
                    or source.evidence != "application" or source.context
                    or not (_variants(source) & _variants(target))):
                raise ValueError(f"Invalid reduction source: {source_route}/{source_step} for {rid}/{sid}")
    return rules
