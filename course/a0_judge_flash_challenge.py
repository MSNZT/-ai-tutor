"""Независимые синтетические контроли Flash: один обычный и один узкий
запрос на новый пример. Только отчёт, без изменений урока или прогресса.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

if __package__:
    from . import a0_judge_calibration as calibration, a0_judge_flash_review as review
else:
    import a0_judge_calibration as calibration
    import a0_judge_flash_review as review

PANEL=calibration.COURSE_ROOT/"calibration/a0_flash_dimension_challenge_v1.json"
PANEL_ID="a0-flash-fresh-dimension-challenge-v1"
CASE_FIELDS=calibration.FIELDS|{"dimension","expected_demonstrated"}


def signature(case):
    return case["task_id"],tuple(calibration.runner.normalize(s) for s in case["response"])


def load_challenge(catalog,path=PANEL):
    panel=json.loads(path.read_text(encoding="utf-8"),object_pairs_hook=calibration.runner.unique_object)
    if (not isinstance(panel,dict) or set(panel)!={"schema_version","panel_id","description","cases"}
            or panel["schema_version"]!=1 or panel["panel_id"]!=PANEL_ID
            or not isinstance(panel["cases"],list)):
        raise ValueError("Неверная панель независимых контролей")
    old=calibration.load_panel(catalog)["cases"]+calibration.load_panel(
        catalog,calibration.SPOKEN_RESERVE_PANEL,spoken_reserve=True)["cases"]
    spoken=[c for c in old if calibration.a0_spoken.supported(catalog.public_task(c["task_id"]))]
    known={(c["task_id"],c["stage"]) for c in spoken}
    signatures={signature(c) for c in spoken}
    ids=set()
    items=[]
    coverage=set()
    for case in panel["cases"]:
        if (not isinstance(case,dict) or set(case)!=CASE_FIELDS
                or not isinstance(case["id"],str) or not case["id"].startswith("flash-challenge.")
                or case["id"] in ids or (case["task_id"],case["stage"]) not in known
                or case["smoke"] is not False
                or case["kind"] not in calibration.POSITIVE|calibration.NEGATIVE
                or not isinstance(case["response"],list)
                or not all(isinstance(s,str) and s.strip() for s in case["response"])
                or not isinstance(case["note"],str) or not case["note"].strip()
                or not isinstance(case["must_not_demonstrate"],list)
                or not isinstance(case["expected_demonstrated"],bool)):
            raise ValueError("Неверный пример challenge")
        task=catalog.public_task(case["task_id"])
        key=catalog.scorer_reference(task["id"])
        dims=set(calibration.content_dimensions(task,key))
        dim=case["dimension"]
        forbidden=set(case["must_not_demonstrate"])
        if (len(dims)<3 or dim not in dims or not forbidden<=dims
                or (case["kind"] in calibration.POSITIVE)!= (not forbidden)
                or case["expected_demonstrated"]!=(dim not in forbidden)
                or case["contract_sha256"]!=calibration.contract_hash(task,key)):
            raise ValueError("Изменился контракт или противоречивые метки: "+case["id"])
        sig=signature(case)
        if sig in signatures:
            raise ValueError("Повтор ранее известной/другой реплики challenge: "+case["id"])
        signatures.add(sig)
        ids.add(case["id"])
        original=review.capture_original(catalog,case)
        item={"case":case,"outcome_id":task["outcome_id"],"dimension":dim,
              "original":original,"original_request_sha256":calibration.sha(original),
              "request":review.focused_request(original,dim)}
        coverage.add((task["outcome_id"],case["expected_demonstrated"]))
        items.append(item)
    # Fixed independent screen: exactly 14 positive and 14 negative criteria
    # covering all seven outcomes to which the selector can apply.
    eligible_outcomes={catalog.public_task(c["task_id"])["outcome_id"] for c in spoken
                       if len(calibration.content_dimensions(catalog.public_task(c["task_id"]),
                                      catalog.scorer_reference(c["task_id"])))>=3}
    if (len(items)!=28 or sum(c["case"]["expected_demonstrated"] for c in items)!=14
            or coverage!={(oid,expected) for oid in eligible_outcomes for expected in (True,False)}):
        raise ValueError("Потерян положительный/отрицательный контроль challenge")
    return panel,items


def criterion_status(expected,focused):
    if not focused["review_valid"]:
        return "invalid_output"
    rating=focused["review_rating"]
    if rating=="ungraded":
        return "abstain"
    if (rating=="demonstrated")==expected:
        return "match"
    return "false_accept" if rating=="demonstrated" else "false_reject"


def simulate(case,baseline,focused):
    # The forced narrow test covers a prespecified criterion. It must not be
    # presented as a recheck of another dimension or a real learner result.
    disputed=review.disputed_dimension(baseline)
    tested=disputed==case["dimension"]==focused["dimension"]
    ratings=dict(baseline["runtime_ratings"])
    reasons=dict(baseline["runtime_reasons"])
    promoted=tested and focused["review_valid"] and focused["review_rating"]=="demonstrated"
    if promoted:
        ratings[disputed]="demonstrated"
        reasons[disputed]=""
    classified=calibration.classify(case,ratings,
        valid=baseline["status"]!="invalid_output",reasons=reasons)
    return {"eligible_dimension":disputed,"covered":tested,
            "eligible_but_untested":bool(disputed and not tested),
            "counterfactual_ratings":ratings,"counterfactual_status":classified["status"],
            "promoted":promoted,
            "wrong_promotion":bool(promoted and case["kind"] not in calibration.POSITIVE),
            "recovered_positive":bool(promoted and case["kind"] in calibration.POSITIVE)}


def run_case(catalog,item,evaluate):
    case=item["case"]
    baseline=calibration.run_case(catalog,case,evaluate)
    if baseline["trace"]["request_sha256"]!=item["original_request_sha256"]:
        raise RuntimeError("Первый запрос отличается от preflight")
    # Always test the frozen criterion, including all negative controls.
    # This is intentionally two calls/sample, NOT the runtime call policy.
    focused=review.evaluate_candidate({**item,"baseline_ratings":baseline["runtime_ratings"]},evaluate)
    focused.pop("decision") # prior helper classifies full task, not criterion-only gold
    return {"id":case["id"],"case":case,"baseline":baseline,"focused":focused,
            "criterion_status":criterion_status(case["expected_demonstrated"],focused),
            "shadow":simulate(case,baseline,focused)}


def summarize(rows,planned,state):
    complete=state=="complete" and len(rows)==planned
    counts=dict(Counter(r["criterion_status"] for r in rows))
    raw=dict(Counter(r["baseline"]["status"] for r in rows))
    runtime=dict(Counter(r["baseline"]["runtime_status"] for r in rows))
    shadow=dict(Counter(r["shadow"]["counterfactual_status"] for r in rows))
    eligible=sum(bool(r["shadow"]["eligible_dimension"]) for r in rows)
    untested=sum(r["shadow"]["eligible_but_untested"] for r in rows)
    return {"planned":planned,"completed":len(rows),"complete":complete,
            "criterion":counts,"baseline_raw":raw,"baseline_runtime":runtime,
            "counterfactual_runtime":shadow,"eligible":eligible,
            "eligible_but_untested":untested,
            "recovered_positives":sum(r["shadow"]["recovered_positive"] for r in rows),
            "wrong_promotions":sum(r["shadow"]["wrong_promotion"] for r in rows),
            "criterion_screen_clean":complete and counts.get("match",0)==planned,
            "not_a_production_policy":True}


def write_report(path,report):
    report["summary"]=summarize(report["results"],len(report["case_ids"]),report["state"])
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    tmp.replace(path)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run",action="store_true")
    parser.add_argument("--budget",type=calibration.parse_budget)
    parser.add_argument("--output")
    args=parser.parse_args(argv)
    if args.run and (not args.budget or not args.output):
        parser.error("--run требует --budget и новый каталог --output")
    catalog=calibration.UnifiedDiagnostic(calibration.COURSE_ROOT,allow_draft=True)
    panel,items=load_challenge(catalog)
    from ai_tutor.config import Config
    config=Config()
    # Both real requests are checked before initializing any model transport.
    pre={"baseline":review.preflight([{**i,"request":i["original"]} for i in items],config.context_tokens),
         "focused":review.preflight(items,config.context_tokens)}
    plan={"model":review.MODEL,"planned_cases":len(items),"max_model_calls":2*len(items),
          "context_preflight":pre,"case_ids":[i["case"]["id"] for i in items]}
    print(json.dumps(plan,ensure_ascii=False,indent=2),flush=True)
    if not all(p["ok"] for p in pre.values()):
        return 2
    if not args.run:
        return 0
    out=calibration.unique_output_directory(args.output)
    if out.exists():
        parser.error("Каталог уже существует; укажи новый --output")
    from ai_tutor.inference.provider import create_provider
    from dataclasses import replace
    if __package__:
        from .provider_selection import CourseProvider,read_deepseek_key
    else:
        from provider_selection import CourseProvider,read_deepseek_key
    key=read_deepseek_key(calibration.ROOT/".env")
    if not key:
        parser.error("Ключ DeepSeek отсутствует в локальном .env/окружении")
    evaluator=CourseProvider(replace(config,deepseek_api_key=key),create_provider,
        selected="deepseek",deepseek_model="deepseek-flash",cloud_allowed=True,budget=args.budget)
    if evaluator.reviewer!=review.MODEL:
        raise RuntimeError("Не настроен DeepSeek Flash")
    try:
        out.mkdir(parents=True,exist_ok=False)
    except FileExistsError:
        parser.error("Каталог уже существует; укажи новый --output")
    path=out/"report.json"
    ident=calibration.identity_for(catalog,panel,panel["cases"],"deepseek",review.MODEL,panel_path=PANEL)
    ident["source_sha256"].update({
        "course/a0_judge_flash_review.py":calibration.file_sha(Path(review.__file__)),
        "course/a0_spoken_review.py":calibration.file_sha(Path(review.focused.__file__)),
        "course/a0_judge_flash_challenge.py":calibration.file_sha(Path(__file__))})
    report={"schema_version":1,"experiment":"flash_fresh_dimension_challenge",
            "identity":ident,"git_revision":calibration.revision(),"budget_usd":args.budget,
            "started_at":calibration.utc_now(),"state":"running","results":[],**plan}
    write_report(path,report)
    try:
        for index,item in enumerate(items,1):
            report["pending_case"]=item["case"]["id"]
            write_report(path,report)
            calls=0
            def evaluate(system,user,schema):
                nonlocal calls
                calls+=1
                if calls>2:
                    raise RuntimeError("Более двух запросов на пример")
                return evaluator.evaluate(system,user,schema,retry=False)
            row=run_case(catalog,item,evaluate)
            if calls!=2:
                raise RuntimeError("Неполная проверка примера")
            report["results"].append(row)
            report.pop("pending_case",None)
            report["usage"]=evaluator.usage()
            report["attempts"]=evaluator.request_counts()
            write_report(path,report)
            print(f"{index}/{len(items)} {row['criterion_status']} {row['id']}",flush=True)
        report["state"]="complete"
    except KeyboardInterrupt:
        report["state"]="interrupted"
    except Exception as exc:
        report["state"]="stopped"
        report["error_type"]=type(exc).__name__
        print("Прогон остановлен: "+type(exc).__name__,file=sys.stderr)
    finally:
        report["finished_at"]=calibration.utc_now()
        report["usage"]=evaluator.usage()
        report["attempts"]=evaluator.request_counts()
        write_report(path,report)
    print("Отчёт: "+str(path.relative_to(calibration.ROOT)))
    print(json.dumps(report["summary"],ensure_ascii=False,indent=2))
    if report["state"]!="complete":
        return 2
    return 0 if report["summary"]["criterion_screen_clean"] and not report["summary"]["wrong_promotions"] else 1


if __name__=="__main__":
    raise SystemExit(main())
