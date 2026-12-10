"""Run authored synthetic scorer probes against any provider callback."""
import json
from pathlib import Path
from time import perf_counter
ROOT=Path(__file__).resolve().parent
def run(grader,evaluate,*,path=None,capture_raw=False,limit=None):
    data=json.loads(Path(path or ROOT/"benchmarks/text_grading.json").read_text(encoding="utf-8"))
    if data["schema_version"]!=1 or data["status"]!="author_draft_not_expert_calibrated":
        raise ValueError("Unknown grading benchmark")
    if limit is not None and (type(limit) is not int or limit<=0):
        raise ValueError("Invalid benchmark limit")
    results=[]
    ids=set()
    for case in data["cases"][:limit]:
        if case["id"] in ids or case["task_id"] not in grader.tasks:
            raise ValueError("Duplicate or unknown benchmark case")
        ids.add(case["id"])
        diagnostic={}
        def wrapped(system,user,schema):
            try:
                raw=evaluate(system,user,schema)
            except Exception as exc:
                diagnostic["provider_exception_type"]=type(exc).__name__
                diagnostic["provider_exception_message"]=str(exc)[:1000]
                raise
            diagnostic["raw_provider_output"]=raw[:12000] if isinstance(raw,str) else None
            diagnostic["raw_provider_type"]=type(raw).__name__
            diagnostic["raw_truncated"]=isinstance(raw,str) and len(raw)>12000
            return raw
        start=perf_counter()
        grade=grader.grade(case["task_id"],case["response"],wrapped if capture_raw and evaluate is not None else evaluate)
        row={"id":case["id"],"expected_rating":case["expected_rating"],"expected_verdict":case["expected_verdict"],
             "grade":grade,"pass":grade["rating"]==case["expected_rating"] and grade["verdict"]==case["expected_verdict"],
             "seconds":round(perf_counter()-start,4)}
        if capture_raw:
            target=grader.tasks[case["task_id"]]
            row["task"]=grader.course.public_task(target,case["task_id"])
            row["response"]=case["response"]
            row["diagnostics"]=diagnostic
        results.append(row)
    model_rows=[r for r in results if r["grade"]["method"]!="deterministic_choice"]
    return {"course_version":grader.course.version,"cases":len(results),"passed":sum(r["pass"] for r in results),
            "model_cases":len(model_rows),"model_passed":sum(r["pass"] for r in model_rows),
            "invalid_provider_outputs":sum(r["grade"]["reason"]=="invalid_provider_output" for r in model_rows),
            "results":results,"warning":"Author-draft probes, not independent human calibration or CEFR evidence. Raw diagnostics only for synthetic cases."}
