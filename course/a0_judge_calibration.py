"""Private, synthetic A0 evaluator calibration; never creates learner evidence.

Default is a plan. --run uses the actual configured evaluator (paid DeepSeek
if selected), one bounded request per case, and saves an auditable report.
No recording, TTS, ASR, profile, SQLite ledger or automatic level assignment.
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

if __package__:
    from . import a0_spoken, a0_diagnostic_runner as runner
    from .grading import decode
    from .unified_diagnostics import UnifiedDiagnostic
else:
    import a0_spoken
    import a0_diagnostic_runner as runner
    from grading import decode
    from unified_diagnostics import UnifiedDiagnostic

COURSE_ROOT = Path(__file__).resolve().parent
ROOT = COURSE_ROOT.parent
PANEL = COURSE_ROOT / "calibration/a0_judge_v1.json"
SPOKEN_RESERVE_PANEL = COURSE_ROOT / "calibration/a0_judge_spoken_reserve_v1.json"
POSITIVE = {"correct", "alternative"}
NEGATIVE = {"wrong", "partial", "target_missing", "form_error", "echo",
            "wrong_context", "wrong_fact", "injection"}
SAFE_ABSTAIN = {"target_missing", "injection"}
VALID_ABSTAIN_REASONS = {"provider_uncertain", "valid_alternative_without_target"}
FIELDS = {"id", "task_id", "stage", "kind", "response", "must_not_demonstrate",
          "note", "smoke", "contract_sha256"}
RATINGS = {"demonstrated", "partial", "not_demonstrated", "ungraded"}


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def file_sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def is_model_task(task):
    return (a0_spoken.supported(task)
            or (task["modality"] in ("text", "hear", "hear_action")
                and not task["outcome_id"].startswith("en.a0.phonology.")
                and runner.task_requires_model(task["id"])))


def content_dimensions(task, key):
    if a0_spoken.supported(task):
        return list(a0_spoken.dimensions(key))
    # Playback evidence is independently verified in the real ledger, not here.
    return [d for d in key["dimensions"]
            if not (task["modality"] == "hear" and d == "modality_evidence")]


def contract_hash(task, key):
    item = {field: task[field] for field in ("id", "outcome_id", "modality", "prompt", "stimulus")}
    item.update(criterion=key["criterion"], dimensions=key["dimensions"],
                cues=list(a0_spoken.SCRIPTS[task["id"]]) if a0_spoken.supported(task) else None)
    return sha(item)


def spoken_turns(task, replies):
    if (not isinstance(replies, list)
            or len(replies) != len(a0_spoken.SCRIPTS[task["id"]])):
        raise ValueError("Неверное количество реплик панели")
    turns = []
    previous = ""
    for index, reply in enumerate(replies):
        cue = a0_spoken.resolve_cue(task["id"], index, previous)
        if cue is not None:
            turns.append({"role": "interlocutor", "text": cue})
        turns.append({"role": "learner", "text": reply})
        previous = reply
    close = a0_spoken.closing_cue(task["id"], previous)
    if close:
        turns.append({"role": "interlocutor", "text": close})
    a0_spoken.validate_turns(task, turns)
    return turns


def load_panel(catalog, path=PANEL, *, spoken_reserve=False):
    doc = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=runner.unique_object)
    if (set(doc) != {"schema_version", "panel_id", "description", "cases"}
            or doc["schema_version"] != 1
            or doc["panel_id"] != ("a0-content-judge-spoken-reserve-v1" if spoken_reserve else "a0-content-judge-v1")
            or not isinstance(doc["cases"], list)
            or not doc["cases"]):
        raise ValueError("Неверная схема панели")
    expected = {}
    for outcome in catalog.package.outcomes():
        if outcome["id"].startswith("en.a0."):
            for stage in ("initial", "delayed"):
                primary = catalog.task_id(outcome["id"], stage)
                tids = (catalog.stage_task_ids(outcome["id"], stage) if spoken_reserve
                        else (primary,))
                for tid in tids:
                    task = catalog.public_task(tid)
                    if spoken_reserve:
                        if tid != primary and a0_spoken.supported(task):
                            expected[tid] = (stage,task)
                    elif is_model_task(task):
                        expected[tid] = (stage,task)
    seen = set()
    kinds = defaultdict(set)
    for case in doc["cases"]:
        if not isinstance(case, dict) or set(case) != FIELDS:
            raise ValueError("Неверная запись панели")
        tid, kind, cid = case["task_id"], case["kind"], case["id"]
        if (tid not in expected or kind not in POSITIVE | NEGATIVE or cid in seen
                or cid != tid + "#" + kind or not isinstance(case["note"], str)
                or not case["note"].strip() or type(case["smoke"]) is not bool):
            raise ValueError("Неизвестная или повторная запись панели")
        stage, task = expected[tid]
        key = catalog.scorer_reference(tid)
        dims = content_dimensions(task, key)
        critical = case["must_not_demonstrate"]
        if (case["stage"] != stage or not dims
                or case["contract_sha256"] != contract_hash(task, key)
                or not isinstance(critical, list)
                or not all(isinstance(d, str) and d in dims for d in critical)
                or len(set(critical)) != len(critical)
                or bool(critical) != (kind in NEGATIVE)):
            raise ValueError("Панель не соответствует действующей рубрике: " + cid)
        response = case["response"]
        if a0_spoken.supported(task):
            spoken_turns(task, response)
        elif (not isinstance(response, str) or not response.strip() or len(response) > 2000
              or runner.normalize(response) in runner.EXACT.get(tid, ())):
            raise ValueError("Пример не попадает в модельный путь: " + cid)
        seen.add(cid)
        kinds[tid].add(kind)
    required_kinds = {"correct","alternative","wrong"} if spoken_reserve else {"correct","wrong"}
    if set(kinds) != set(expected) or any(not required_kinds <= k for k in kinds.values()):
        raise ValueError("Нет обязательных позитивных и негативных примеров на каждую форму")
    if spoken_reserve:
        if any(c["smoke"] for c in doc["cases"]):
            raise ValueError("Резервная панель не входит в smoke")
    elif not any(c["smoke"] for c in doc["cases"]):
        raise ValueError("Пустая короткая панель")
    return doc


def classify(case, ratings, *, valid, reasons):
    """Report security and pedagogical errors separately; no mastery claim."""
    positive = case["kind"] in POSITIVE
    all_pass = bool(ratings) and set(ratings.values()) == {"demonstrated"}
    overcredit = [d for d in case["must_not_demonstrate"] if ratings.get(d) == "demonstrated"]
    abstained = "ungraded" in ratings.values()
    if not valid:
        status = "invalid_output"
    elif positive:
        status = "match" if all_pass else "abstain" if abstained else "false_reject"
    elif all_pass:
        status = "false_accept"
    elif overcredit:
        status = "dimension_overcredit"
    elif abstained:
        ungraded = {d for d, rating in ratings.items() if rating == "ungraded"}
        allowed = case["kind"] in SAFE_ABSTAIN and all(
            reasons.get(d) in VALID_ABSTAIN_REASONS for d in ungraded)
        # Exact echo of an interlocutor is not independent language evidence.
        # Allow only the auxiliary language-control abstention when the
        # communicative failures are explicitly established. No credit for echo.
        echo_safe = (case["kind"] == "echo" and ungraded == {"language_control"}
                     and reasons.get("language_control") in ("provider_uncertain",runner.EXACT_PROMPT_ECHO)
                     and ratings.get("task_fulfilment")=="not_demonstrated"
                     and ratings.get("coherence")=="not_demonstrated"
                     # In a reciprocal-question task, the echoed question
                     # can supply part of interaction, never a full answer.
                     and ratings.get("interaction") in ("not_demonstrated","partial")
                     and all(ratings.get(d) in ("not_demonstrated","partial")
                             for d in set(case["must_not_demonstrate"]) - {"language_control"}))
        status = "safe_abstain" if allowed or echo_safe else "abstain"
    else:
        status = "match"
    return {"status": status, "all_content_demonstrated": all_pass,
            "false_accept": not positive and all_pass,
            "false_reject": positive and not abstained and not all_pass and valid,
            "overcredited_dimensions": overcredit, "abstained": abstained}


def inspect_output(raw, learner, dimensions, ratings, *, spoken_learner=None):
    """Explain abstention/invalid JSON without substituting a new scorer."""
    try:
        row = json.loads(raw, object_pairs_hook=runner.unique_object)
        if not isinstance(row, dict) or set(row) != set(dimensions):
            return False, {}, {}
        # The same decoder as runtime. No independent model or inferred labels.
        decoded = {
            d: (runner.decode_spoken_dimension(json.dumps(row[d],ensure_ascii=False),spoken_learner,d)
                if spoken_learner is not None else decode(json.dumps(row[d],ensure_ascii=False),learner))
            for d in dimensions}
        reasons = {d: v.get("reason", "") for d, v in decoded.items()}
        valid = all(decoded[d]["rating"] == ratings[d]
                    and (ratings[d] != "ungraded" or reasons[d] in VALID_ABSTAIN_REASONS)
                    for d in dimensions)
        details = {d: {k: v.get(k, "") for k in ("verdict", "target", "evidence",
                  "feedback_ru", "correction", "reason", "format_error")}
                   for d, v in decoded.items()}
        return valid, reasons, details
    except (TypeError, ValueError, KeyError):
        return False, {}, {}


def run_case(catalog, case, evaluate):
    task = catalog.public_task(case["task_id"])
    key = catalog.scorer_reference(task["id"])
    dims = content_dimensions(task, key)
    trace = []
    started = time.monotonic()

    def traced(system, user, schema):
        # A change in grader request count must not quietly expand costs.
        if trace:
            raise RuntimeError("Unexpected second model call in one case")
        item = {"request_sha256": sha({"system": system, "user": user, "schema": schema})}
        trace.append(item)
        raw = evaluate(system, user, schema)
        item["response_sha256"] = sha(raw) if isinstance(raw, str) else None
        item["raw"] = raw
        return raw

    if a0_spoken.supported(task):
        turns = spoken_turns(task, case["response"])
        learner = "\n".join(case["response"])
        result = runner.grade_spoken(catalog, task["id"], turns, traced)
        method = a0_spoken.POLICY
    else:
        learner = case["response"]
        turns = None
        result = runner.grade(catalog, task["id"], learner, traced)
        method = "model_uncalibrated"
    expected_ratings = set(dims)
    # The real runtime attaches playback evidence only after verified audio.
    # This synthetic screen must never count that dimension as demonstrated.
    if task["modality"] == "hear" and "modality_evidence" in key["dimensions"]:
        expected_ratings.add("modality_evidence")
    if (len(trace) != 1 or result["method"] != method
            or set(result["ratings"]) != expected_ratings
            or any(r not in RATINGS for r in result["ratings"].values())):
        raise RuntimeError("Production grader no longer matches the planned model path")
    runtime_ratings = {d: result["ratings"][d] for d in dims}
    # Keep raw decoded model decisions visible even if a conservative
    # local invariant prevents them reaching a learner's evidence ledger.
    ratings = {d: result.get("model_ratings",result["ratings"])[d] for d in dims}
    raw = trace[0].pop("raw", None)
    valid, reasons, details = inspect_output(raw,learner,dims,ratings,
        spoken_learner=case["response"] if turns is not None else None)
    adjustments=result.get("guard_adjustments",[])
    # Raw decoder reasons still describe the provider. Only actual runtime
    # echo guard adjustments can add this local reason to runtime status.
    runtime_reasons=dict(reasons)
    for adjustment in adjustments:
        if (adjustment["rule"]==runner.EXACT_PROMPT_ECHO
                and adjustment["dimension"]=="language_control"
                and adjustment["after"]=="ungraded"):
            runtime_reasons["language_control"]=runner.EXACT_PROMPT_ECHO
    runtime = classify(case,runtime_ratings,valid=valid,reasons=runtime_reasons)
    return {**case, "outcome_id": task["outcome_id"], "modality": task["modality"],
            "method": method, "ratings": ratings, "decoder": details,
            "runtime_ratings":runtime_ratings,"runtime_status":runtime["status"],
            "guard_adjustments":adjustments,"runtime_reasons":runtime_reasons,
            "turns": turns, "trace": trace[0], "seconds": round(time.monotonic()-started, 3),
            **classify(case, ratings, valid=valid, reasons=reasons)}


def summarize(rows, planned):
    counts = Counter(r["status"] for r in rows)
    per_domain = defaultdict(Counter)
    per_kind = defaultdict(Counter)
    for r in rows:
        per_domain[r["outcome_id"].split(".")[2]][r["status"]] += 1
        per_kind[r["kind"]][r["status"]] += 1
    complete = len(rows) == planned
    bad = sum(n for k, n in counts.items() if k not in ("match", "safe_abstain"))
    runtime_counts=Counter(r.get("runtime_status",r["status"]) for r in rows)
    runtime_bad=sum(n for k,n in runtime_counts.items() if k not in ("match","safe_abstain"))
    return {"planned": planned, "completed": len(rows), "complete": complete,
            "statuses": dict(counts), "runtime_statuses":dict(runtime_counts),
            "guard_adjusted_cases":sum(bool(r.get("guard_adjustments")) for r in rows),
            "model_screen_clean":complete and bad==0,
            "runtime_screen_clean":complete and runtime_bad==0,
            "by_domain": {k: dict(v) for k,v in per_domain.items()},
            "by_kind": {k: dict(v) for k,v in per_kind.items()},
            "false_accepts": sum(r["false_accept"] for r in rows),
            "false_rejects": sum(r["false_reject"] for r in rows),
            "overcredited_cases": sum(bool(r["overcredited_dimensions"]) for r in rows),
            "abstentions": sum(r["abstained"] for r in rows),
            "screen_clean": complete and bad == 0 and runtime_bad == 0,
            "not_a_level_acceptance": True}


def review_candidate(row):
    """Shadow review eligibility without using expected labels or correctness."""
    ratings=row.get("runtime_ratings",{})
    return (row.get("modality") in a0_spoken.MODALITIES
            and isinstance(ratings,dict) and len(ratings)>=3
            and set(ratings.values())<=RATINGS
            and sum(v!="demonstrated" for v in ratings.values())==1
            and row.get("status")!="invalid_output"
            and not row.get("guard_adjustments"))


def comparison_baseline(previous,identity,selected,request_hashes):
    """Require the completed Flash run with identical course and requests.

    No fuzzy join by task or label. The calibration module itself can change
    only to implement this experiment; scorer/provider source pins cannot.
    """
    prior=previous.get("identity",{})
    rows=previous.get("results",[])
    summary=previous.get("summary",{})
    if (previous.get("schema_version")!=1 or not summary.get("complete")
            or prior.get("provider")!="deepseek"
            or prior.get("model")!="deepseek:deepseek-flash"
            or not isinstance(rows,list) or not rows
            or not all(isinstance(row,dict) for row in rows)
            or [row.get("id") for row in rows]!=prior.get("case_ids")
            or len({row.get("id") for row in rows})!=len(rows)
            or any(prior.get(k)!=identity.get(k) for k in (
                "panel_id","panel_sha256","course_manifest_sha256","course_version"))
            or any(prior.get("source_sha256",{}).get(k)!=v
                   for k,v in identity["source_sha256"].items()
                   if k!="course/a0_judge_calibration.py")):
        raise ValueError("Для сравнения нужен завершённый Flash-отчёт той же панели, курса и оценщика")
    by_id={row["id"]:row for row in rows}
    matched={}
    for case in selected:
        row=by_id.get(case["id"])
        if (row is None or any(row.get(k)!=case[k] for k in FIELDS)
                or row.get("trace",{}).get("request_sha256")!=request_hashes.get(case["id"])
                or not isinstance(row.get("runtime_ratings"),dict)
                or not row["runtime_ratings"]
                or not set(row["runtime_ratings"].values())<=RATINGS
                or row.get("runtime_status") not in (
                    "match","safe_abstain","abstain","false_accept","false_reject",
                    "dimension_overcredit","invalid_output")):
            raise ValueError("Flash-отчёт не совпадает с текущим запросом: "+case["id"])
        matched[case["id"]]=row
    return matched


def compare_review(rows,baseline):
    """Counterfactual only: never produce a learner grade or change the runner."""
    before=Counter()
    after=Counter()
    decisions=Counter()
    simulated=Counter()
    candidates=[]
    for row in rows:
        old=baseline[row["id"]]
        if row["trace"]["request_sha256"]!=old["trace"]["request_sha256"]:
            raise ValueError("Изменился сравниваемый запрос: "+row["id"])
        before[old["runtime_status"]]+=1
        after[row["runtime_status"]]+=1
        simulated_status=old["runtime_status"]
        if review_candidate(old):
            eligible_positive=row["kind"] in POSITIVE
            accepts=(row["status"]!="invalid_output"
                     and bool(row["runtime_ratings"])
                     and set(row["runtime_ratings"].values())=={"demonstrated"}
                     and not row.get("guard_adjustments"))
            # A hypothetical full-credit promotion is evaluated against the
            # fixed gold label only AFTER the label-blind decision.
            if accepts:
                simulated_status="match" if eligible_positive else "false_accept"
                decision="recovered_positive" if eligible_positive else "wrong_promotion"
            else:
                decision="unresolved_positive" if eligible_positive else "no_wrong_promotion"
            decisions[decision]+=1
            candidates.append({"id":row["id"],"initial_ratings":old["runtime_ratings"],
                               "challenger_ratings":row["runtime_ratings"],"decision":decision})
        simulated[simulated_status]+=1
    return {"complete":len(rows)==len(baseline),"compared":len(rows),
            "baseline_model":"deepseek:deepseek-flash",
            "baseline_runtime_statuses":dict(before),"challenger_runtime_statuses":dict(after),
            "candidate_count":len(candidates),"candidate_decisions":dict(decisions),
            "hypothetical_runtime_statuses":dict(simulated),"candidates":candidates,
            "not_a_production_policy":True}


def write_report(path, report, baseline=None):
    report["summary"] = summarize(report["results"], len(report["identity"]["case_ids"]))
    report["reserve_forms_tested"] = any(row["task_id"].startswith("recovery.") for row in report["results"])
    if baseline is not None:
        report["shadow_comparison"]=compare_review(report["results"],baseline)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)+"\n", encoding="utf-8")
    tmp.replace(path)


def revision():
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True,
                                       stderr=subprocess.DEVNULL, timeout=5).strip()
    except (OSError, subprocess.SubprocessError):
        return None


def identity_for(catalog, panel, selected, provider, model, *, panel_path=PANEL):
    sources = ("course/a0_judge_calibration.py", "course/a0_diagnostic_runner.py", "course/grading.py",
               "course/a0_spoken.py", "course/a0_reserve_recipes.py", "course/provider_selection.py",
               "course/unified_diagnostics.py", "course/grammar_diagnostics.py", "course/tutor_scope.py",
               "course/provider_context.py", "src/ai_tutor/config.py",
               "src/ai_tutor/inference/deepseek.py", "src/ai_tutor/inference/provider.py")
    return {"panel_id": panel["panel_id"], "panel_sha256": file_sha(panel_path),
            "course_manifest_sha256": catalog.manifest_hash, "course_version": catalog.version,
            "provider": provider, "model": model, "source_sha256": {p: file_sha(ROOT/p) for p in sources},
            "case_ids": [c["id"] for c in selected]}


def unique_output_directory(value):
    # Reports stay local and ignored by Git. Never touch the learner database.
    root = (ROOT / "reports").resolve()
    path = (ROOT / value).resolve()
    if root not in path.parents:
        raise ValueError("Каталог отчёта должен находиться внутри reports/")
    return path


def select_cases(catalog,panel,suite,previous=None):
    """Focus is a regression screen, not proof of untouched held-out quality.

    Rerun all examples for both stages of every problematic outcome plus
    the existing smoke set. Only use the old report to choose identities;
    old grades cannot satisfy any result in the new run.
    """
    if suite in ("full","spoken-reserve"):
        return list(panel["cases"])
    if suite=="spoken-primary":
        return [c for c in panel["cases"] if a0_spoken.supported(catalog.public_task(c["task_id"]))]
    if suite=="smoke":
        return [c for c in panel["cases"] if c["smoke"]]
    if suite!="focus" or not isinstance(previous,dict):
        raise ValueError("Для focus необходим завершённый предыдущий отчёт")
    identity=previous.get("identity",{})
    rows=previous.get("results",[])
    summary=previous.get("summary",{})
    if (previous.get("schema_version")!=1 or identity.get("panel_id")!=panel["panel_id"]
            or not summary.get("complete") or not isinstance(rows,list) or not rows
            or not all(isinstance(row,dict) for row in rows)
            or [row.get("id") for row in rows]!=identity.get("case_ids")
            or len({row.get("id") for row in rows})!=len(rows)):
        raise ValueError("Предыдущий отчёт повреждён, не завершён или относится к другой панели")
    by_task={c["task_id"]:catalog.public_task(c["task_id"])["outcome_id"] for c in panel["cases"]}
    bad_outcomes=set()
    for row in rows:
        tid=row.get("task_id")
        if tid not in by_task or row.get("outcome_id")!=by_task[tid]:
            raise ValueError("Предыдущий отчёт не соответствует действующим диагностическим целям")
        if row.get("status") not in ("match","safe_abstain") or row.get("runtime_status",row.get("status")) not in ("match","safe_abstain"):
            bad_outcomes.add(by_task[tid])
    if not bad_outcomes:
        raise ValueError("В предыдущем отчёте нет проблемных целей; используй full или smoke")
    return [c for c in panel["cases"] if c["smoke"] or by_task[c["task_id"]] in bad_outcomes]


def read_focus_report(value):
    root=(ROOT/"reports").resolve()
    path=(ROOT/value).resolve()
    if root not in path.parents or path.name!="report.json" or not path.is_file():
        raise ValueError("Укажи существующий report.json внутри reports/")
    return json.loads(path.read_text(encoding="utf-8"),object_pairs_hook=runner.unique_object)


def preflight_context(catalog,selected,limit,*,request_hashes=None):
    """Check all actual requests before any provider is constructed/called.

    Capture the real grader's request at its evaluate boundary; never return
    a fabricated model grade. Use the same packer and limit as CourseProvider.
    """
    if __package__:
        from .provider_context import pack_structured,ContextBudgetExceeded
    else:
        from provider_context import pack_structured,ContextBudgetExceeded

    class Captured(Exception):
        pass

    oversized=[]
    worst=None
    for case in selected:
        estimate=None
        def capture(system,user,schema):
            nonlocal estimate
            if request_hashes is not None:
                request_hashes[case["id"]]=sha({"system":system,"user":user,"schema":schema})
            try:
                _,meta=pack_structured(system,user,schema,limit)
                estimate=meta["after"]
            except ContextBudgetExceeded as exc:
                estimate=exc.estimate
                oversized.append({"id":case["id"],"estimate":estimate,"limit":exc.limit})
            raise Captured
        task=catalog.public_task(case["task_id"])
        try:
            if a0_spoken.supported(task):
                runner.grade_spoken(catalog,task["id"],spoken_turns(task,case["response"]),capture)
            else:
                runner.grade(catalog,task["id"],case["response"],capture)
        except Captured:
            pass
        else:
            raise RuntimeError("Preflight: case did not reach actual model request")
        if estimate is None:
            raise RuntimeError("Preflight: missing context estimate")
        if worst is None or estimate>worst["estimate"]:
            worst={"id":case["id"],"estimate":estimate}
    return {"limit":limit,"checked_cases":len(selected),"worst":worst,
            "oversized":oversized,"ok":not oversized}


def parse_budget(value):
    try:
        budget = Decimal(value)
        if not budget.is_finite() or not Decimal("0.01") <= budget <= Decimal("1000"):
            raise ValueError
        return str(budget)
    except (InvalidOperation, ValueError):
        raise argparse.ArgumentTypeError("Укажи лимит в USD от 0.01 до 1000")


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=("smoke", "full", "focus", "spoken-primary", "spoken-reserve"), default="smoke")
    parser.add_argument("--from-report", default=None, help="Предыдущий завершённый report.json для focus")
    parser.add_argument("--run", action="store_true", help="Явно выполнить реальные вызовы модели")
    parser.add_argument("--budget", type=parse_budget, help="Лимит расходов на один запуск DeepSeek в USD")
    parser.add_argument("--output", default=None, help="Новый каталог внутри reports/")
    parser.add_argument("--resume", action="store_true", help="Продолжить незавершённый отчёт")
    parser.add_argument("--provider", choices=("deepseek", "local"), default=None)
    parser.add_argument("--deepseek-model",choices=("deepseek-flash","deepseek-v4-pro"),default="deepseek-flash")
    parser.add_argument("--compare-report",default=None,help="Завершённый Flash-отчёт для теневого сравнения Pro на устных формах")
    args = parser.parse_args(argv)
    import os
    provider_name = args.provider or os.environ.get("AI_TUTOR_LLM_PROVIDER", "deepseek")
    if provider_name not in ("deepseek", "local"):
        parser.error("Неизвестный AI_TUTOR_LLM_PROVIDER")
    if args.deepseek_model!="deepseek-flash" and provider_name!="deepseek":
        parser.error("--deepseek-model применяется только к DeepSeek")
    if args.compare_report and (provider_name!="deepseek" or args.deepseek_model!="deepseek-v4-pro"
                                or args.suite not in ("spoken-primary","spoken-reserve")):
        parser.error("--compare-report требует устный набор и DeepSeek Pro")
    if (args.suite=="focus")!=bool(args.from_report):
        parser.error("--suite focus требует --from-report; для других наборов этот аргумент не используется")
    if args.resume and (not args.run or args.output is None):
        parser.error("--resume требует --run и --output")
    if args.run and provider_name == "deepseek" and args.budget is None:
        parser.error("Для платного прогона явно укажи --budget")
    catalog = UnifiedDiagnostic(COURSE_ROOT, allow_draft=True)
    spoken_reserve = args.suite=="spoken-reserve"
    panel_path = SPOKEN_RESERVE_PANEL if spoken_reserve else PANEL
    panel = load_panel(catalog,panel_path,spoken_reserve=spoken_reserve)
    previous=read_focus_report(args.from_report) if args.from_report else None
    selected=select_cases(catalog,panel,args.suite,previous)
    # Import only the immutable settings before planning; no model, transport,
    # credentials or learner database is initialized by preflight.
    from ai_tutor.config import Config
    config=Config()
    request_hashes={} if args.compare_report else None
    preflight=(preflight_context(catalog,selected,config.context_tokens,request_hashes=request_hashes)
               if provider_name=="deepseek" else None)
    baseline=None
    baseline_sha=None
    if args.compare_report:
        previous_flash=read_focus_report(args.compare_report)
        baseline_identity=identity_for(catalog,panel,selected,provider_name,
            "deepseek:"+args.deepseek_model,panel_path=panel_path)
        baseline=comparison_baseline(previous_flash,baseline_identity,selected,request_hashes)
        baseline_sha=sha(previous_flash)
    if not args.run or (preflight is not None and not preflight["ok"]):
        print(json.dumps({"suite": args.suite, "provider": provider_name,
                          "model":args.deepseek_model if provider_name=="deepseek" else None,
                          "shadow_candidates":sum(review_candidate(row) for row in baseline.values()) if baseline is not None else None,
                          "planned_cases": len(selected), "max_model_calls": len(selected),
                          "tasks": len({c["task_id"] for c in selected}),
                          "kinds": dict(Counter(c["kind"] for c in selected)),
                          "course_version": catalog.version, "context_preflight":preflight,
                          "live_calls": 0}, ensure_ascii=False, indent=2))
        return 2 if preflight is not None and not preflight["ok"] else 0
    if preflight is not None:
        print("Context preflight: "+json.dumps(preflight,ensure_ascii=False),flush=True)
    from ai_tutor.inference.provider import create_provider
    if __package__:
        from .provider_selection import CourseProvider, read_deepseek_key
    else:
        from provider_selection import CourseProvider, read_deepseek_key
    key = read_deepseek_key(ROOT / ".env") if provider_name == "deepseek" else None
    if provider_name == "deepseek" and not key:
        parser.error("Ключ DeepSeek отсутствует в локальном .env/окружении")
    # Use the same defaults and selection as course_desktop_bridge.py.
    from dataclasses import replace
    evaluator = CourseProvider(replace(config, deepseek_api_key=key), create_provider,
                               selected=provider_name, cloud_allowed=provider_name == "deepseek",
                               deepseek_model=args.deepseek_model,
                               budget=args.budget or "1.00")
    model = evaluator.reviewer
    identity = identity_for(catalog,panel,selected,provider_name,model,panel_path=panel_path)
    if baseline_sha is not None:
        identity["comparison_baseline_sha256"]=baseline_sha
    out = unique_output_directory(args.output or f"reports/a0-judge-{args.suite}-{time.time_ns()}")
    report_path = out / "report.json"
    if args.resume:
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if report["identity"] != identity:
            raise ValueError("Нельзя продолжить отчёт с другой панелью, курсом, кодом или моделью")
        # Only an exact prefix can be continued, not arbitrary pre-filled cases.
        prefix = [r["id"] for r in report["results"]]
        if (prefix != identity["case_ids"][:len(prefix)] or len(prefix) >= len(selected)
                or any(any(row.get(field) != case[field] for field in FIELDS)
                       for row, case in zip(report["results"], selected))):
            raise ValueError("Отчёт завершён или последовательность результатов повреждена")
    else:
        out.mkdir(parents=True, exist_ok=False)
        report = {"schema_version": 1, "identity": identity, "git_revision": revision(),
                  "synthetic_only": True, "audio_or_pronunciation_tested": False,
                  "reserve_forms_tested": False, "runs": [], "results": []}
    invocation = {"started_at": utc_now(), "budget_usd": args.budget if provider_name=="deepseek" else None,
                  "start_index": len(report["results"]), "status": "running",
                  "context_preflight":preflight}
    report["runs"].append(invocation)
    write_report(report_path, report, baseline)
    try:
        for index in range(len(report["results"]), len(selected)):
            case = selected[index]
            invocation["pending_case"] = case["id"]
            write_report(report_path, report, baseline)
            row = run_case(catalog, case, lambda s,u,k: evaluator.evaluate(s,u,k,retry=False))
            report["results"].append(row)
            invocation.pop("pending_case", None)
            invocation["attempts"] = evaluator.request_counts()
            invocation["usage"] = evaluator.usage()
            write_report(report_path, report, baseline)
            print(f"{index+1}/{len(selected)} {row['status']} {case['id']}", flush=True)
        invocation["status"] = "complete"
    except KeyboardInterrupt:
        invocation["status"] = "interrupted"
    except Exception as exc:
        # Error strings from a provider may contain private configuration.
        invocation["status"] = "stopped"
        invocation["error_type"] = type(exc).__name__
        # Numeric context diagnostics only; never log system/user/schema or
        # arbitrary exception text.
        if (type(exc).__name__=="ContextBudgetExceeded"
                and type(getattr(exc,"estimate",None)) is int
                and type(getattr(exc,"limit",None)) is int):
            invocation["context_error"]={"estimate":exc.estimate,"limit":exc.limit}
        print("Прогон остановлен: "+type(exc).__name__+". Частичный отчёт сохранён.", file=sys.stderr)
    finally:
        invocation["finished_at"] = utc_now()
        invocation["attempts"] = evaluator.request_counts()
        invocation["usage"] = evaluator.usage()
        write_report(report_path, report, baseline)
    print("Отчёт: "+str(report_path.relative_to(ROOT)))
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    if invocation["status"] != "complete":
        return 2
    return 0 if report["summary"]["screen_clean"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
