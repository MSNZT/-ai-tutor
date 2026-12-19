"""Trace explicit grammar-focused function words without inflating lexical quotas."""
import hashlib
import json
import re
from pathlib import Path
if __package__:
    from .lexical_breadth_audit import normal,LEVELS
else:
    from lexical_breadth_audit import normal,LEVELS

PATH="authoring/lexis/grammar_focus.json"

def load_focus(root):
    root=Path(root)
    manifest=json.loads((root/"manifest.json").read_bytes())
    entries={e["id"]:e for e in manifest["materials"] if e["kind"]=="grammar_unit"}
    trajectory=json.loads((root/"trajectory.json").read_bytes())["levels"]
    data=json.loads((root/PATH).read_bytes())
    if (set(data)!={"schema_version","status","note","groups"} or data["schema_version"]!=1
            or data["status"]!="author_draft" or not isinstance(data["note"],str)
            or not isinstance(data["groups"],list)):
        raise ValueError("Invalid grammar-focus crosswalk")
    result={}
    seen=set()
    for group in data["groups"]:
        if set(group)!={"level","outcome_id","scope_ru","forms"}:
            raise ValueError("Invalid grammar focus group")
        level,oid=group["level"],group["outcome_id"]
        entry=entries.get("material."+oid+".unit")
        if (level not in LEVELS or oid in seen or entry is None
                or entry["objective_ids"]!=[oid] or not oid.startswith("en."+level.lower()+".grammar.")
                or not isinstance(group["scope_ru"],str) or not group["scope_ru"].strip()
                or not isinstance(group["forms"],list) or not group["forms"]):
            raise ValueError("Invalid grammar-focus scope")
        seen.add(oid)
        phases=[p["id"] for p in trajectory[level] if oid in p["outcomes"]]
        if len(phases)!=1:
            raise ValueError("Grammar focus has no unique owning phase")
        path=(root/entry["path"]).resolve()
        if not path.is_relative_to(root.resolve()):
            raise ValueError("Grammar focus material outside course")
        raw=path.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=entry["sha256"]:
            raise ValueError("Grammar focus material hash mismatch")
        material=json.loads(raw)
        if material["level"]!=level:
            raise ValueError("Grammar focus level mismatch")
        # A mention in an exercise/example alone is not an explicit lesson.
        teaching=" ".join(normal(s["text"]) for s in material["steps"]
                          if s["type"] in ("meaning","form","contrast") and "text" in s)
        if not material["tasks"]:
            raise ValueError("Missing grammar practice tasks")
        for form in group["forms"]:
            if (not isinstance(form,str) or not re.fullmatch(r"[a-z]+",form)
                    or form in result or not re.search(r"(?<![a-z])"+re.escape(form)+r"(?![a-z])",teaching)):
                raise ValueError("Missing, invalid or duplicate explicit grammar form: "+str(form))
            result[form]={"level":level,"phase":phases[0],"outcome_id":oid,
                          "scope_ru":group["scope_ru"],"status":"explicit_grammar_focus_not_mastery"}
    return dict(sorted(result.items()))

def summarize_focus(root,headwords):
    links=load_focus(root)
    levels={}
    for level in LEVELS:
        scope=LEVELS[:LEVELS.index(level)+1]
        taught={w for w,row in links.items() if row["level"] in scope}
        separately_authored={w for w,row in headwords.items() if row["first_level"] in scope}
        levels[level]={"explicit_grammar_forms":len(taught),
                       "also_standalone_headwords":len(taught&separately_authored),
                       "grammar_focus_only_forms":len(taught-separately_authored)}
    return {"levels":levels,"links":links,
            "warning":"Narrow grammar functions, not all senses; kept outside lexical quota and independent mastery."}
