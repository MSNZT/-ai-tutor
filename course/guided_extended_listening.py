"""Supplementary listening bank: original scripts, private keys, formative only.

A labelled multi-party script may be rendered in one local voice. Neither
synthetic playback nor a typed comprehension answer establishes an accent,
natural-speed listening, spoken production, or an independent CEFR result.
"""
import json
import re
if __package__:
    from .guided_transfer import OPEN_LISTENING_BOUNDS,_text,_unique_pairs
else:
    from guided_transfer import OPEN_LISTENING_BOUNDS,_text,_unique_pairs

LEVELS=("A1","A2","B1","B2")
GENRES=frozenset(("announcement","dialogue","message","directions","conversation",
                  "voicemail","instructions","story","podcast","interview","opinion",
                  "combined","panel","lecture","commentary","report"))

def load_extended_listening(course,level):
    if level not in LEVELS:
        return {}
    path=course.package.root/"authoring"/"lessons"/"extended_listening.json"
    if not path.is_file():
        return {}
    raw=json.loads(path.read_bytes(),object_pairs_hook=_unique_pairs)
    if (not isinstance(raw,dict) or set(raw)!={"schema_version","levels"}
            or type(raw["schema_version"]) is not int or raw["schema_version"]!=1
            or not isinstance(raw["levels"],dict) or set(raw["levels"])!=set(LEVELS)):
        raise ValueError("Invalid extended listening package")
    phases=raw["levels"][level]
    if not isinstance(phases,dict) or set(phases)!={p["id"] for p in course.trajectory[level]}:
        raise ValueError("Invalid listening phase inventory")
    ids=set(); sources=set(); covered=set()
    expected={o for p in course.trajectory[level] for o in p["outcomes"]
              if o.startswith(f"en.{level.lower()}.listening.")}
    lo,hi=OPEN_LISTENING_BOUNDS[level]
    for phase,tasks in phases.items():
        scope=set(course.phase_outcomes(level,phase))
        if not isinstance(tasks,list) or len(tasks)>4:
            raise ValueError("Invalid extended listening block")
        for t in tasks:
            if not isinstance(t,dict) or set(t)!={"id","kind","outcome","genre","instruction",
                    "stimulus","audio","criteria","review_tip","review_summary"}:
                raise ValueError("Invalid extended listening fields")
            tid=t["id"]; outcome=t["outcome"]
            if (t["kind"]!="listening_open" or not isinstance(tid,str)
                    or not re.fullmatch(level.lower()+r"\.listen\.0[1-4]\.[a-z_]+",tid)
                    or tid in ids or tid.split(".")[2]!=phase.rsplit(".",1)[-1]
                    or not isinstance(outcome,str) or outcome not in scope
                    or not (outcome in expected or outcome==f"en.{level.lower()}.integration.01.o01")
                    or not isinstance(t["genre"],str) or t["genre"] not in GENRES):
                raise ValueError("Invalid extended listening identity or scope")
            ids.add(tid); covered.add(outcome)
            if not all(_text(t[k],n) for k,n in (("instruction",500),("stimulus",600),
                    ("audio",2600),("review_tip",500),("review_summary",600))):
                raise ValueError("Invalid extended listening text")
            audio=t["audio"]
            normalized=" ".join(audio.casefold().split())
            if (not lo<=len(audio.split())<=hi or not re.search(r"[a-z]",audio,re.I)
                    or re.search(r"[а-яё]",audio,re.I) or normalized in sources
                    or normalized in " ".join((t["instruction"]+" "+t["stimulus"]).casefold().split())):
                raise ValueError("Invalid or exposed listening script")
            sources.add(normalized)
            combined=t["genre"]=="combined"
            if combined!=(level in ("B1","B2") and outcome==f"en.{level.lower()}.integration.01.o01"):
                raise ValueError("Invalid written-plus-spoken source scope")
            if combined and "\n\n" not in t["stimulus"]:
                raise ValueError("Missing written source")
            criteria=t["criteria"]
            if not isinstance(criteria,list) or not 2<=len(criteria)<=4:
                raise ValueError("Invalid extended listening criteria")
            keys=set()
            for c in criteria:
                if (not isinstance(c,dict) or set(c)!={"id","label","rubric"}
                        or not isinstance(c["id"],str) or not re.fullmatch("[a-z_]+",c["id"])
                        or c["id"] in keys or not _text(c["label"],160) or not _text(c["rubric"],500)):
                    raise ValueError("Invalid extended listening criterion")
                keys.add(c["id"])
    if not expected<=covered:
        raise ValueError("Missing direct listening goal")
    return phases
