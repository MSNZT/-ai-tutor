"""Separate sense placement before lexical authoring; model decisions are drafts."""
from pathlib import Path
import json
import re
from collections import Counter

if __package__:
    from .lexical_breadth_audit import inventory,normal,LEVELS
    from .lexical_completion import policy
else:
    from lexical_breadth_audit import inventory,normal,LEVELS
    from lexical_completion import policy

SYSTEM = """You are an English curriculum planner for Russian-speaking learners. Return JSON only:
{"groups":[{"level":"A1","phase":"a1.phase.01","outcome_id":"en.a1.lexis.01.o01","items":[{"expression":"word","pos":"noun","meaning_ru":"одно точное значение","learning_target":"productive_target","prerequisite_ids":["en.a1.grammar.01.o01"]}]}],"deferred":[{"expression":"word","reason":"specific reason","suggested_level":"B1"}]}.
Choose a common specific sense and POS, not the spelling alone. The suggested level is a frequency proposal, NOT mandatory. Use any supplied scope, or defer a word instead of forcing a rare meaning or unrelated theme. Group 2–5 words that naturally share one communicative situation, within one outcome; do not make artificial groups just to fill quotas. Every requested spelling exactly once, in groups or deferred. Each meaning_ru is a precise Russian gloss for a single sense. For existing words, propose a genuinely different common sense only at a level later than every existing sense; do not paraphrase an existing gloss. Use productive_target for useful neutral speech, receptive_first for words appropriate to understand rather than actively use. A0 must be productive, basic and audio-first. List grammar and lexical outcome prerequisites from the available prefix, not future topics. Do not equate available curriculum with learner mastery. If no good placement exists, defer with a suggested level or null. No examples, markup or invented IDs."""
FIELDS={"expression","pos","meaning_ru","learning_target","prerequisite_ids"}
GROUP={"level","phase","outcome_id","items"}

def load(root,name):
    return json.loads((Path(root)/name).read_bytes())

def old_senses(root, words):
    selected=set(words)
    result={w:[] for w in words}
    for s in inventory(root,"C1"):
        w=normal(s["expression"])
        if w in selected:
            result[w].append({k:s[k] for k in ("id","level","pos","meaning_ru","example","learning_target")})
    return result

def context(root, plan, chunk):
    trajectory=load(root,"trajectory.json")["levels"]
    outcomes={o["id"]:o for o in load(root,"outcomes.json")["outcomes"]}
    start=LEVELS.index(plan["from_level"])
    end=LEVELS.index(plan["through"])
    proposed=LEVELS.index(chunk["level"])
    # Bounded adjustment; larger moves go into the explicit deferred queue.
    allowed=set(LEVELS[max(start,proposed-1):min(end,proposed+1)+1])
    prior=[]
    scopes=[]
    phases=[]
    for level in LEVELS[:end+1]:
        for phase in trajectory[level]:
            for oid in phase["outcomes"]:
                o=outcomes[oid]
                if o["domain"] in ("grammar","lexis"):
                    prior.append(oid)
            phases.append({"id":phase["id"],"level":level,"available_outcomes":list(prior)})
            if level in allowed:
                for oid in phase["outcomes"]:
                    o=outcomes[oid]
                    if o["domain"]=="lexis":
                        scopes.append({"level":level,"phase":phase["id"],"outcome_id":oid,
                                       "topic":phase["title"],"statement":o["statement"]})
    relevant={x for p in phases if p["level"] in allowed for x in p["available_outcomes"]}
    return {"proposed_level":chunk["level"],"words":chunk["words"],"kind":chunk.get("kind","new"),
            "existing_senses":old_senses(root,chunk["words"]),
            "scopes":scopes,"phase_prefix":[p for p in phases if p["level"] in allowed],
            "outcomes":{x:outcomes[x]["statement"] for x in sorted(relevant)}}

def validate(root, plan, chunk, result, ctx=None):
    if not isinstance(result,dict) or set(result)!={"groups","deferred"} or not all(isinstance(result[k],list) for k in result):
        raise ValueError("Invalid placement JSON")
    ctx=ctx if ctx is not None else context(root,plan,chunk)
    allowed={(s["level"],s["phase"],s["outcome_id"]) for s in ctx["scopes"]}
    prefix={p["id"]:set(p["available_outcomes"]) for p in ctx["phase_prefix"]}
    prior=ctx["existing_senses"]
    p=policy(root)
    seen=[]
    for g in result["groups"]:
        if not isinstance(g,dict) or set(g)!=GROUP or (g["level"],g["phase"],g["outcome_id"]) not in allowed:
            raise ValueError("Invalid placement scope")
        if not isinstance(g["items"],list) or not 1<=len(g["items"])<=5:
            raise ValueError("Placement groups require 1–5 items")
        for item in g["items"]:
            if not isinstance(item,dict) or set(item)!=FIELDS:
                raise ValueError("Invalid placement item")
            w=item["expression"]
            if not isinstance(w,str) or w not in chunk["words"] or item["pos"] not in p["eligible_pos"]:
                raise ValueError("Unknown placement word or POS")
            gloss=item["meaning_ru"]
            if not isinstance(gloss,str) or gloss.strip()!=gloss or not 1<=len(gloss)<=200 or not re.search(r"[А-Яа-яЁё]",gloss):
                raise ValueError("Invalid placement gloss")
            mode=item["learning_target"]
            if mode not in ("productive_target","receptive_first") or (g["level"]=="A0" and mode!="productive_target"):
                raise ValueError("Invalid placement learning target")
            prerequisites=item["prerequisite_ids"]
            if (not isinstance(prerequisites,list) or any(not isinstance(x,str) for x in prerequisites)
                    or len(set(prerequisites))!=len(prerequisites) or not set(prerequisites)<=prefix[g["phase"]]):
                raise ValueError("Unknown or future prerequisite")
            old=prior[w]
            if chunk.get("kind","new")=="extension":
                if not old or any(LEVELS.index(x["level"])>=LEVELS.index(g["level"]) for x in old):
                    raise ValueError("Extension must be later than all existing senses")
                if any(x["pos"]==item["pos"] and normal(x["meaning_ru"])==normal(gloss) for x in old):
                    raise ValueError("Duplicate existing sense")
            elif old:
                raise ValueError("New target already exists")
            seen.append(w)
    for row in result["deferred"]:
        if (not isinstance(row,dict) or set(row)!={"expression","reason","suggested_level"}
                or row["expression"] not in chunk["words"] or not isinstance(row["reason"],str)
                or not row["reason"].strip() or row["suggested_level"] not in (*LEVELS,None)):
            raise ValueError("Invalid deferred placement")
        seen.append(row["expression"])
    if Counter(seen)!=Counter(chunk["words"]):
        raise ValueError("Placement lost, duplicated or invented a word")
    return result


# SYSTEM above is retained solely for checking the previous checkpoint contract.
WIRE_SYSTEM_V1 = """You assign English senses for Russian-speaking learners. Return JSON only:
{"groups":[{"scope":1,"items":[{"expression":"word","pos":"noun","meaning_ru":"точный перевод","learning_target":"productive_target","prerequisites":[1]}]}],"deferred":[{"expression":"word","reason":"why not placed","suggested_level":"A1"}]}.
Use ONLY numeric scope keys from scopes and numeric prerequisite keys from prerequisites. Never output phase, level or outcome IDs in groups: Python resolves the scope. A prerequisite's available_from must be <= scope's phase_order. Select only necessary prerequisites. Each spelling occurs exactly once across groups and deferred. Groups have 2–5 words naturally sharing a communicative situation. Defer isolated or unsuitable words, malformed corpus forms, and words whose common sense needs a level outside the offered scopes; suggested_level may be null. Choose common precise sense, not a rare sense to force a level. For extensions, choose a genuinely different common sense later than ALL existing senses; otherwise defer. A0 only productive_target and basic audio-first English. Use receptive_first for words best understood rather than actively used. Use only the listed POS. No examples, lesson materials or extra fields. Keep decisions concise."""

# Placement must not force artificial thematic pairs. A singleton is a valid
# assignment, and only later authoring decides the pedagogical presentation.
WIRE_SYSTEM = WIRE_SYSTEM_V1.replace(
    "Groups have 2–5 words naturally sharing a communicative situation. Defer isolated or unsuitable words,",
    "Each group may have 1–5 words. A single suitable word is a valid group; do not defer it merely because it has no partner. Group only naturally related words with the same scope. Defer unsuitable words,") + """
IMPORTANT: proposed_level is a corpus hint, not a restriction to that level. Inspect ALL supplied scopes, including neighbouring levels. If a valid meaning has a directly relevant scope at another offered level, place it there rather than deferring it to that same level. A scope's goal must directly support the new sense; appearing incidentally in an example is NOT sufficient. For function words, distinguish the grammatical use from the lexical goal. Do not assign an unrelated lexical goal just to fit a spelling. If none of the offered goals directly support the common use, defer and explain the missing teaching topic and suggested level. A defer is an unresolved curriculum gap, not an accepted lesson."""


def wire_context(ctx):
    """Use one local key per legal scope/prerequisite, never model-authored IDs."""
    phases=ctx.get("phase_prefix",[])
    orders={p["id"]:i for i,p in enumerate(phases,1)}
    first={}
    for phase in phases:
        for oid in phase["available_outcomes"]:
            first.setdefault(oid,orders[phase["id"]])
    # Grammar is the necessary explicit prerequisite crosswalk for lexical
    # placement. Lexical familiarity is checked separately by the reviewer.
    prereq=[(oid,order) for oid,order in first.items() if ".grammar." in oid]
    scope_map={i:s for i,s in enumerate(ctx.get("scopes",[]),1)}
    prereq_map={i:oid for i,(oid,_) in enumerate(prereq,1)}
    payload={"proposed_level":ctx.get("proposed_level"),"kind":ctx.get("kind"),
        "words":ctx.get("words",[]),"existing_senses":ctx.get("existing_senses",{}),
        "eligible_pos":["noun","verb","adjective","adverb","preposition","conjunction",
                        "pronoun","determiner","article","modal","auxiliary","particle",
                        "interjection","formula"],
        "scopes":[{"key":i,"level":s["level"],"phase_order":orders[s["phase"]],
                    "topic":s["topic"],"goal":s["statement"]} for i,s in scope_map.items()],
        "prerequisites":[{"key":i,"available_from":order,"goal":ctx["outcomes"][oid]}
                          for i,(oid,order) in enumerate(prereq,1)]}
    return payload,scope_map,prereq_map


def decode_wire(result, scope_map, prereq_map):
    """Strictly decode compact model JSON into the existing canonical contract."""
    if not isinstance(result,dict) or set(result)!={"groups","deferred"} or not isinstance(result["groups"],list):
        raise ValueError("Invalid compact placement response")
    groups=[]
    for group in result["groups"]:
        if not isinstance(group,dict) or set(group)!={"scope","items"}:
            raise ValueError("Expected group with numeric scope and items")
        key=group["scope"]
        if type(key) is not int or key not in scope_map:
            raise ValueError("Unknown numeric placement scope")
        if not isinstance(group["items"],list):
            raise ValueError("Invalid compact placement items")
        scope=scope_map[key]
        items=[]
        for item in group["items"]:
            if not isinstance(item,dict) or set(item)!=(FIELDS-{"prerequisite_ids"})|{"prerequisites"}:
                raise ValueError("Invalid compact placement item")
            keys=item["prerequisites"]
            if not isinstance(keys,list) or any(type(k) is not int or k not in prereq_map for k in keys):
                raise ValueError("Unknown numeric prerequisite")
            items.append({**{k:v for k,v in item.items() if k!="prerequisites"},
                          "prerequisite_ids":[prereq_map[k] for k in keys]})
        if not items:
            raise ValueError("Empty placement group")
        # A long same-scope assignment can be split deterministically without
        # losing or inventing a sense. No artificial pairing across scopes.
        for start in range(0,len(items),5):
            groups.append({**{k:scope[k] for k in ("level","phase","outcome_id")},
                           "items":items[start:start+5]})
    return {"groups":groups,"deferred":result["deferred"]}


def assigned_context(ctx, assignment):
    """No repeated full phase prefixes or unused neighbouring scope choices."""
    scopes={(s["level"],s["phase"],s["outcome_id"]):s for s in ctx["scopes"]}
    prefixes={p["id"]:p["available_outcomes"] for p in ctx["phase_prefix"]}
    grammar={}
    groups=[]
    for group in assignment["groups"]:
        scope=scopes[(group["level"],group["phase"],group["outcome_id"])]
        known=[oid for oid in prefixes[group["phase"]] if ".grammar." in oid]
        for oid in known:
            grammar[oid]=ctx["outcomes"][oid]
        groups.append({"scope":scope,"available_grammar_ids":known})
    return {"groups":groups,"grammar":grammar,"existing_senses":ctx["existing_senses"]}
