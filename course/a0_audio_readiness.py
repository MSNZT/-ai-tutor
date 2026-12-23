"""Local A0 audio readiness report: no model, no approval, no private text."""
import argparse
from collections import Counter,defaultdict
import json
from pathlib import Path
import wave

if __package__:
    from .audio_assets import recording_queue,inspect_candidate_file,verify_assets
    from .a0_audio_plan import plans,PRACTICE_KINDS
    from .audio_review import atomic_json
else:
    from audio_assets import recording_queue,inspect_candidate_file,verify_assets
    from a0_audio_plan import plans,PRACTICE_KINDS
    from audio_review import atomic_json

ROOT=Path(__file__).resolve().parent


def read_index(path,queue,expected):
    if not path.exists():
        return None
    data=json.loads(path.read_bytes())
    if (not isinstance(data,dict) or data.get("schema_version")!=1
            or data.get("course_version")!=queue["course_version"]
            or not isinstance(data.get("assets"),list)):
        raise ValueError("Индекс устарел или имеет неверный формат; новый каталог обязателен")
    ids=[]
    for row in data["assets"]:
        if not isinstance(row,dict) or not isinstance(row.get("clip_id"),str) or row["clip_id"] not in expected:
            raise ValueError("Неизвестный клип в индексе")
        ids.append(row["clip_id"])
    if len(set(ids))!=len(ids):
        raise ValueError("Дублирование clip_id в индексе")
    return data


def readiness(root,asset_root):
    root,asset_root=Path(root).resolve(),Path(asset_root).resolve()
    if asset_root.is_relative_to(root):
        raise ValueError("Приватные записи должны находиться вне пакета курса")
    queue=recording_queue(root)
    plan=plans(root,queue) # verify all 51 current directions and segment sources
    jobs={j["clip_id"]:j for j in queue["jobs"]}
    selected={cid:j for cid,j in jobs.items() if j["level"]=="A0"}
    rows={cid:{"clip_id":cid,"scope":"practice" if j["source_kind"] in PRACTICE_KINDS else
               "recovery" if j["source_kind"]=="recovery" else "diagnostic",
               "candidate":"missing","admitted":False} for cid,j in selected.items()}
    errors=[]
    candidate_state=reviewed_state="missing"
    try:
        index=read_index(asset_root/"index.json",queue,selected)
        if index is not None:
            candidate_state="current"
            passed=[]
            for item in index["assets"]:
                cid=item["clip_id"]
                try:
                    status=item["review"]["status"]
                    if status not in ("pending","failed","passed"):
                        raise ValueError("Неверный статус кандидата")
                    inspect_candidate_file(selected[cid],item,asset_root)
                    rows[cid]["candidate"]=status
                    if status=="passed":
                        passed.append(item)
                except (OSError,ValueError,TypeError,KeyError,wave.Error,EOFError) as exc:
                    rows[cid]["candidate"]="invalid"
                    errors.append("candidate "+cid+": "+str(exc))
            if passed:
                result=verify_assets(root,asset_root,{**index,"assets":passed})
                accepted={a["clip_id"] for a in result["assets"]}
                for item in passed:
                    if item["clip_id"] not in accepted:
                        rows[item["clip_id"]]["candidate"]="invalid"
                errors.extend("candidate "+err for err in result["errors"])
    except (OSError,ValueError,TypeError,KeyError) as exc:
        candidate_state="invalid"
        errors.append("index.json: "+str(exc))
    duplicates=[]
    try:
        reviewed=read_index(asset_root/"reviewed.json",queue,jobs)
        if reviewed is not None:
            result=verify_assets(root,asset_root,reviewed)
            if result["errors"]:
                # Runtime rejects the entire reviewed index, not just bad rows.
                reviewed_state="invalid"
                errors.extend("reviewed "+err for err in result["errors"])
            else:
                reviewed_state="current"
                admitted={a["clip_id"] for a in result["assets"]}&set(selected)
                hashes=defaultdict(list)
                for item in reviewed["assets"]:
                    if item["clip_id"] in admitted:
                        cid=item["clip_id"]
                        rows[cid]["admitted"]=True
                        hashes[item["sha256"]].append(cid)
                # Same actual WAV across practice and independent forms (or
                # across independent forms) is not fresh acoustic evidence.
                duplicates=[sorted(cids) for cids in hashes.values() if len(cids)>1 and
                    any(rows[cid]["scope"]!="practice" for cid in cids)]
    except (OSError,ValueError,TypeError,KeyError) as exc:
        reviewed_state="invalid"
        errors.append("reviewed.json: "+str(exc))
    summary={}
    for scope in ("practice","diagnostic","recovery"):
        group=[r for r in rows.values() if r["scope"]==scope]
        summary[scope]={"planned":len(group),"candidate":dict(Counter(r["candidate"] for r in group)),
                        "admitted":sum(r["admitted"] for r in group)}
    ready=reviewed_state=="current" and all(r["admitted"] for r in rows.values()) and not duplicates
    return {"schema_version":1,"course_version":queue["course_version"],
            "planned":len(plan),"candidate_index":candidate_state,"reviewed_index":reviewed_state,
            "summary":summary,"duplicate_diagnostic_wave_groups":duplicates,
            "missing_reviewed":[r["clip_id"] for r in rows.values() if not r["admitted"]],
            "errors":errors,"all_recordings_admitted_and_distinct":ready,
            "rows":list(rows.values()),
            "warning":"Integrity and declared human reviews only; not a listening test or A0 acceptance."}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--asset-root",type=Path,required=True)
    parser.add_argument("--output",type=Path)
    args=parser.parse_args()
    output=args.output.resolve() if args.output else None
    if output is not None and not output.is_relative_to((ROOT.parent/"reports").resolve()):
        parser.error("Сохраняй отчёты в reports/")
    report=readiness(ROOT,args.asset_root)
    if output is not None:
        atomic_json(output,report)
    print(json.dumps({k:v for k,v in report.items() if k!="rows"},ensure_ascii=False,indent=2))
    return 0 if report["all_recordings_admitted_and_distinct"] else 1


if __name__=="__main__":
    raise SystemExit(main())
