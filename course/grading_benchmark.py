"""Run authored draft scorer probes against any provider callback."""
import json
from pathlib import Path
from time import perf_counter
ROOT=Path(__file__).resolve().parent
def run(grader,evaluate,*,path=None):
    data=json.loads(Path(path or ROOT/"benchmarks/text_grading.json").read_text(encoding="utf-8"))
    if data["schema_version"]!=1 or data["status"]!="author_draft_not_expert_calibrated":
        raise ValueError("Unknown grading benchmark")
    results=[]
    ids=set()
    for case in data["cases"]:
        if case["id"] in ids or case["task_id"] not in grader.tasks:
            raise ValueError("Duplicate or unknown benchmark case")
        ids.add(case["id"])
        start=perf_counter()
        grade=grader.grade(case["task_id"],case["response"],evaluate)
        results.append({"id":case["id"],"expected_rating":case["expected_rating"],"expected_verdict":case["expected_verdict"],
                        "grade":grade,"pass":grade["rating"]==case["expected_rating"] and grade["verdict"]==case["expected_verdict"],
                        "seconds":round(perf_counter()-start,4)})
    return {"course_version":grader.course.version,"cases":len(results),"passed":sum(r["pass"] for r in results),
            "results":results,"warning":"Author-draft probes, not independent human calibration or CEFR evidence."}
