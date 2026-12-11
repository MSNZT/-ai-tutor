"""Run V2 text grading probes on the installed local model; no learner data."""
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
    parser.add_argument("--guided",action="store_true",help="Opt in to installed LLGuidance token masking")
    args=parser.parse_args()
    if args.limit is not None and args.limit<=0:
        parser.error("--limit must be positive")
    os.environ["AI_TUTOR_GUIDED"]="1" if args.guided else "0"
    os.environ["HF_HUB_OFFLINE"]="1"
    os.environ["TRANSFORMERS_OFFLINE"]="1"
    from ai_tutor.config import Config,MODELS
    from ai_tutor.inference.provider import create_provider
    from course.reader import CoursePackage
    from course.learning import PracticeCourse
    from course.grading import TextGrader
    from course.grading_benchmark import run
    if args.model not in MODELS:
        parser.error("Unknown cached local model")
    from course_provider import CourseProvider
    provider=CourseProvider(Config(),create_provider,selected=args.provider,local_model=args.model,
                            budget=args.deepseek_budget,cloud_allowed=args.provider=="deepseek")
    grader=TextGrader(PracticeCourse(CoursePackage(ROOT/"course",allow_draft=True)))
    report=run(grader,provider.evaluate,capture_raw=True,limit=args.limit)
    report["guided"]=args.guided
    report["model"]=MODELS[args.model] if args.provider=="local" else "deepseek-flash"
    report["provider"]=provider.reviewer
    report["usage"]=provider.usage()
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(f"{report['passed']}/{report['cases']} draft probes passed; model {report['model_passed']}/{report['model_cases']}; invalid format {report['invalid_provider_outputs']}")
    return 0 if report["passed"]==report["cases"] else 1
if __name__=="__main__":
    raise SystemExit(main())
