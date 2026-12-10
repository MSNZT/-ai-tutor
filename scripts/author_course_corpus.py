"""Optional offline Mac adapter for vocabulary batch authoring."""
import argparse
import json
import os
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--queue",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--model",default="gemma-12b-q4")
    p.add_argument("--limit",type=int,default=20)
    p.add_argument("--level",choices=("A1","A2","B1","B2","C1"))
    args=p.parse_args()
    if args.queue.resolve()==args.output.resolve() or args.output.resolve().is_relative_to(ROOT/"course"):
        p.error("Use a separate derived output outside course/")
    os.environ["HF_HUB_OFFLINE"]="1"
    os.environ["TRANSFORMERS_OFFLINE"]="1"
    from ai_tutor.config import Config,MODELS
    from ai_tutor.inference.provider import create_provider
    from dataclasses import replace
    from huggingface_hub import snapshot_download
    from course.reader import CoursePackage
    from course.corpus_authoring import author_batch
    if args.model not in MODELS:
        p.error("Unknown cached local model")
    revision=Path(snapshot_download(repo_id=MODELS[args.model],local_files_only=True)).name
    provider=create_provider(replace(Config(),provider="local",model=args.model))
    queue=json.loads(args.queue.read_text(encoding="utf-8"))
    report=author_batch(queue,CoursePackage(ROOT/"course",allow_draft=True),args.output,provider.extract_structured,
                        provider_identity=MODELS[args.model]+"@"+revision,limit=args.limit,level=args.level)
    print(json.dumps(report,ensure_ascii=False,indent=2))
if __name__=="__main__":
    main()
