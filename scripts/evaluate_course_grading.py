"""Run synthetic course grading probes; no learner data."""
import argparse
import json
import os
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model",default="gemma-12b-q4")
    parser.add_argument("--provider",choices=("deepseek","local"),default="local",help="Explicit opt-in to cloud grading of synthetic probes")
    parser.add_argument("--deepseek-budget",default="1.00")
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--limit",type=int,help="Run first N synthetic probes")
    parser.add_argument("--suite",choices=("text","guided-dialogue","guided-tutor","tutor-scope","beta-tutor","beta-support"),default="text")
    parser.add_argument("--dialogue-phase",choices=("a0.phase.02","a0.phase.04"),default="a0.phase.02")
    parser.add_argument("--guided",action="store_true",help="Opt in to installed LLGuidance token masking")
    args=parser.parse_args()
    if args.limit is not None and args.limit<=0:
        parser.error("--limit must be positive")
    os.environ["AI_TUTOR_GUIDED"]="1" if args.guided else "0"
    os.environ["HF_HUB_OFFLINE"]="1"
    os.environ["TRANSFORMERS_OFFLINE"]="1"
    from ai_tutor.config import Config,MODELS
    from ai_tutor.inference.provider import create_provider
    if args.model not in MODELS:
        parser.error("Unknown cached local model")
    from course.provider_selection import CourseProvider,read_deepseek_key
    key=read_deepseek_key(ROOT/".env") if args.provider=="deepseek" else None
    if args.provider=="deepseek" and not key:
        parser.error("Set DEEPSEEK_API_KEY in the environment or local .env")
    provider=CourseProvider(Config(deepseek_api_key=key),create_provider,selected=args.provider,local_model=args.model,
                            budget=args.deepseek_budget,cloud_allowed=args.provider=="deepseek")
    if args.suite=="guided-tutor":
        from course.guided_tutor_benchmark import run
        report=run(ROOT/"course",provider.evaluate,limit=args.limit)
    elif args.suite=="beta-tutor":
        from course.beta_semantic_benchmark import run
        report=run(ROOT/"course",provider.evaluate,limit=args.limit)
    elif args.suite=="beta-support":
        from course.beta_support_benchmark import run
        report=run(provider.evaluate,limit=args.limit)
    elif args.suite=="tutor-scope":
        from course.tutor_scope_benchmark import run
        report=run(provider.evaluate,limit=args.limit)
    elif args.suite=="guided-dialogue":
        from course.guided_dialogue_benchmark import run
        report=run(ROOT/"course",provider.evaluate,limit=args.limit,phase=args.dialogue_phase)
    else:
        from course.reader import CoursePackage
        from course.learning import PracticeCourse
        from course.grading import TextGrader
        from course.grading_benchmark import run
        grader=TextGrader(PracticeCourse(CoursePackage(ROOT/"course",allow_draft=True)))
        report=run(grader,provider.evaluate,capture_raw=True,limit=args.limit)
    report["guided"]=args.guided
    report["model"]=MODELS[args.model] if args.provider=="local" else "deepseek-flash"
    report["provider"]=provider.reviewer
    report["usage"]=provider.usage()
    report["transport_attempts"]=provider.request_counts()
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    summary=f"{report['passed']}/{report['cases']} draft probes passed"
    if args.suite=="text":
        summary+=f"; model {report['model_passed']}/{report['model_cases']}; invalid format {report['invalid_provider_outputs']}"
    print(summary)
    return 0 if report["passed"]==report["cases"] else 1
if __name__=="__main__":
    raise SystemExit(main())
