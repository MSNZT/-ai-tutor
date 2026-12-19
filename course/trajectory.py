"""Authored draft thematic trajectory. Navigation only; no mastery claim."""
import hashlib
import json
from copy import deepcopy

DEPENDENCY_REVIEW_PATH="authoring/dependency_reviews.json"


def dependency_chronology(root,trajectory,entries,read):
    """Classify reverse recommendations while keeping the hard graph ordered."""
    positions={oid:(li,pi,oi)
               for li,level in enumerate(("A0","A1","A2","B1","B2","C1"))
               for pi,phase in enumerate(trajectory.get(level,[]))
               for oi,oid in enumerate(phase["outcomes"])}
    if set(positions)!=set(entries):
        raise ValueError("Incomplete curriculum chronology")
    edges={"recommended":0,"hard":0}
    warnings={}
    hard_violations=[]
    for oid in positions:
        for kind,key in (("recommended","recommended_prior_outcomes"),("hard","hard_prerequisites")):
            priors=entries[oid][key]
            if len(set(priors))!=len(priors):
                raise ValueError("Duplicate curriculum dependency: "+oid)
            for prior in priors:
                edges[kind]+=1
                if prior not in positions or prior==oid:
                    raise ValueError("Invalid curriculum dependency: "+prior)
                if positions[prior]>=positions[oid]:
                    row={"prior":prior,"outcome":oid,"prior_position":positions[prior],
                         "outcome_position":positions[oid]}
                    if kind=="hard":
                        hard_violations.append(row)
                    else:
                        warnings[prior,oid]=row
    reviews={}
    if (root/DEPENDENCY_REVIEW_PATH).is_file():
        raw=json.loads(read(root,DEPENDENCY_REVIEW_PATH).read_bytes())
        if (not isinstance(raw,dict) or set(raw)!={"schema_version","reviews"}
                or type(raw["schema_version"]) is not int or raw["schema_version"]!=1
                or not isinstance(raw["reviews"],list)):
            raise ValueError("Invalid dependency review schema")
        for review in raw["reviews"]:
            if (not isinstance(review,dict) or set(review)!={"prior","outcome","decision","rationale"}
                    or any(not isinstance(value,str) or not value.strip() for value in review.values())
                    or review["decision"] not in ("parallel","reinforcement")):
                raise ValueError("Invalid reverse dependency review")
            pair=(review["prior"],review["outcome"])
            if pair not in warnings or pair in reviews:
                raise ValueError(f"Stale or duplicate reverse dependency review: {pair}")
            reviews[pair]={**warnings[pair],**review}
    return {"dependency_edges":edges,"hard_order_violations":hard_violations,
            "recommended_order_warnings":list(warnings.values()),
            "unreviewed_reverse_recommendations":[row for pair,row in warnings.items() if pair not in reviews],
            "reviewed_reverse_recommendations":[reviews[pair] for pair in warnings if pair in reviews]}

def load_trajectory(root,manifest,outcomes,read):
    index=manifest["trajectory"]
    if set(index)!={"path","sha256"}:
        raise ValueError("Invalid trajectory index")
    raw=read(root,index["path"]).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=index["sha256"]:
        raise ValueError("Trajectory hash mismatch")
    data=json.loads(raw)
    if set(data)!={"schema_version","status","levels"} or data["schema_version"]!=1 or data["status"]!="draft":
        raise ValueError("Invalid trajectory schema")
    expected={o["id"]:o for o in outcomes}
    if set(data["levels"])!={o["level"] for o in outcomes}:
        raise ValueError("Trajectory level mismatch")
    seen=set()
    for level,phases in data["levels"].items():
        if not isinstance(phases,list) or not phases:
            raise ValueError("Empty trajectory level")
        for i,p in enumerate(phases,1):
            if set(p)!={"id","title","goal","outcomes"} or p["id"]!=f"{level.lower()}.phase.{i:02}" or not all(isinstance(p[k],str) and p[k].strip() for k in ("title","goal")) or not p["outcomes"]:
                raise ValueError("Invalid trajectory phase")
            domains=set()
            for oid in p["outcomes"]:
                if oid in seen or oid not in expected or expected[oid]["level"]!=level:
                    raise ValueError("Duplicate or unknown trajectory outcome: "+oid)
                seen.add(oid)
                domains.add(expected[oid]["domain"])
            if len(domains)<3:
                raise ValueError("Trajectory must mix skill domains")
    if seen!=set(expected):
        raise ValueError("Incomplete trajectory coverage")
    return deepcopy(data["levels"])
