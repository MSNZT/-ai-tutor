"""Context-specific equivalences; no fuzzy matching or relaxed form drills."""
import json
PATH="authoring/lessons/response_policy.json"

def load_rules(root):
    path=root/PATH
    if not path.is_file():
        return {"aliases":{},"replies":{}}
    data=json.loads(path.read_bytes())
    if (not isinstance(data,dict) or set(data)!={"schema_version","aliases","replies"}
            or data["schema_version"]!=1 or not isinstance(data["aliases"],dict)
            or not isinstance(data["replies"],dict)):
        raise ValueError("Invalid guided response policy")
    return {"aliases":data["aliases"],"replies":data["replies"]}

def validate_rules(plan,rules,normalize,canonical):
    aliases={}
    replies={}
    for sid,variants in rules["aliases"].items():
        if sid not in plan.steps:
            continue
        step=plan.steps[sid][1]
        if (step["kind"] not in ("recall","respond") or step.get("strict_form")
                or not isinstance(variants,dict) or not variants):
            raise ValueError("Alias must belong to a non-strict oral response: "+sid)
        existing={canonical(a):a for a in step["accept"]}
        accepted={}
        for alternative,answer in variants.items():
            if (not isinstance(alternative,str) or not alternative or len(alternative)>120
                    or normalize(alternative)!=alternative or answer not in step["accept"]):
                raise ValueError("Invalid guided response alias: "+sid)
            key=canonical(alternative)
            if key in existing or key in accepted:
                raise ValueError("Duplicate or ambiguous guided response alias: "+sid)
            accepted[key]=answer
        aliases[sid]=accepted
    for sid,row in rules["replies"].items():
        if sid not in plan.steps:
            continue
        step=plan.steps[sid][1]
        if (step["kind"]!="respond" or not isinstance(row,dict)
                or set(row)!={"cue","previous","replacement"}
                or row["cue"]!=step["cue"] or row["previous"]!=step.get("reply")
                or not isinstance(row["replacement"],str) or not row["replacement"].strip()
                or len(row["replacement"])>120 or row["replacement"]==row["previous"]):
            raise ValueError("Tutor reply correction does not match authored contract: "+sid)
        replies[sid]=row["replacement"]
    return aliases,replies

def check_rule_coverage(rules,plans):
    all_steps={sid for plan in plans for sid in plan.steps}
    if not (set(rules["aliases"])|set(rules["replies"]))<=all_steps:
        raise ValueError("Unknown step in guided response policy")
