"""Summarize local beta reports without exposing learner content.

Usage is missing if the process died before a final report; never treat
unknown cost as zero. Transport attempts include retry calls. Logical
provider measurements may include several attempts and waits.
"""
from collections import Counter
import argparse
import json
import math
from pathlib import Path

def percentile(values,q):
    return sorted(values)[max(0,math.ceil(q*len(values))-1)] if values else None

def summarize(paths):
    routes=Counter()
    decisions=Counter()
    attempts=Counter()
    durations={}
    costs=[]
    cloud_tokens=Counter()
    unknown_requests=0
    missing_usage=0
    cloud_sessions_with_missing_tokens=0
    sessions=0
    for path in paths:
        sessions+=1
        usage=None
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            row=json.loads(line)
            if row.get("type")=="usage":
                usage=row
            if row.get("type")!="event":
                continue
            if row.get("stage")=="tutor_route" and row.get("route"):
                routes[row["route"]]+=1
            if row.get("stage")=="tutor_decision" and row.get("decision"):
                decisions[row["decision"]]+=1
            if type(row.get("duration_ms")) is int:
                durations.setdefault(row["stage"],[]).append(row["duration_ms"])
        if usage is None:
            missing_usage+=1
            continue
        counts=usage["transport_attempts"]
        attempts.update(counts)
        if counts.get("deepseek",0):
            tokens=usage.get("cloud_tokens")
            if tokens is None:
                cloud_sessions_with_missing_tokens+=1
            else:
                unknown_requests+=tokens["unknown_requests"]
                cloud_tokens.update({k:v for k,v in tokens.items() if k in ("requests","prompt_tokens","cached_prompt_tokens","completion_tokens","unknown_requests")})
            if "estimated_peak_usd" in usage:
                costs.append(usage["estimated_peak_usd"])
    total=sum(routes.values())
    return {"sessions":sessions,"guided_oral_turns":total,"routes":dict(routes),"decisions":dict(decisions),
            "semantic_share":(routes["semantic"]+routes["practice_semantic"])/total if total else None,
            "transport_attempts":dict(attempts),"sessions_missing_final_usage":missing_usage,
            "cloud_sessions_missing_token_usage":cloud_sessions_with_missing_tokens,
            "cloud_requests_unknown_usage":unknown_requests,
            "reported_cloud_tokens":dict(cloud_tokens),
            "reported_cloud_estimate_usd":sum(costs) if costs else None,
            "latency_ms":{k:{"count":len(v),"p50":percentile(v,.5),"p95":percentile(v,.95)} for k,v in durations.items()},
            "scope":"observed route and transport telemetry; not proficiency or complete cost"}

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("reports",type=Path,nargs="+")
    args=parser.parse_args()
    print(json.dumps(summarize(args.reports),ensure_ascii=False,indent=2))
