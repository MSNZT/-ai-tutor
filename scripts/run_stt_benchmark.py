#!/usr/bin/env python3
"""Offline-inference comparison on Mac: isolated dependencies, common corpus, compact results."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time
import zipfile
from voice_beta_journal import sync_json
from stt_bench_metrics import score,summarize
from report_paths import new_report_path, resolve_report_path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
ENGINES={"whisper-current":None,"whisper-auto":None,"whisper-large":None,
         "parakeet-v3":"parakeet-mlx","qwen-06":"mlx-audio","qwen-17":"mlx-audio"}

def run(command,log,timeout):
    with log.open("a",encoding="utf-8") as out:
        return subprocess.run(command,stdout=out,stderr=subprocess.STDOUT,timeout=timeout,check=False).returncode

def environment(package,base,folder,download,log):
    if package is None:return base
    env=folder/package
    python=env/"bin/python"
    marker=env/"benchmark-package.json"
    if marker.is_file() and python.is_file():return python
    if not download:raise ValueError("Candidate environment not prepared; use --download")
    folder.mkdir(parents=True,exist_ok=True)
    if not python.is_file() and run([str(base),"-m","venv",str(env)],log,180):raise RuntimeError("venv failed")
    if run([str(python),"-m","pip","install",package],log,900):raise RuntimeError("pip failed; inspect setup log")
    # Freeze dependencies in a dedicated environment, never upgrade the
    # existing tutor .venv. Subsequent runs reuse this environment.
    with (env/"requirements.lock").open("w") as out:
        subprocess.run([str(python),"-m","pip","freeze"],stdout=out,check=True,timeout=60)
    sync_json(marker,{"package":package})
    return python

def read_rows(path):
    if not path.exists():return []
    result=[]
    for line in path.read_text().splitlines():
        try:result.append(json.loads(line))
        except json.JSONDecodeError:break
    return result

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--voice-root",type=Path,required=True)
    parser.add_argument("--archive",type=Path)
    parser.add_argument("--corpus",type=Path,help="Reuse the exact frozen corpus directory")
    parser.add_argument("--output",type=Path,help="Новый ZIP с результатами (по умолчанию reports/)")
    parser.add_argument("--work-root",type=Path,default=Path.home()/"ai-tutor-validation"/"stt-bench")
    parser.add_argument("--engines",nargs="+",choices=list(ENGINES),default=["whisper-current","whisper-auto","parakeet-v3","qwen-06","qwen-17","whisper-large"])
    parser.add_argument("--archive-limit",type=int,default=180)
    parser.add_argument("--voices",type=int,choices=(1,2,3),default=2)
    parser.add_argument("--engine-timeout",type=int,default=2400)
    parser.add_argument("--download",action="store_true",help="Permit free model/package downloads; all inference stays local")
    args=parser.parse_args()
    if sys.platform!="darwin" or platform.machine()!="arm64":parser.error("Apple Silicon macOS required")
    if not 0<=args.archive_limit<=500 or not 60<=args.engine_timeout<=7200:parser.error("Invalid limits")
    try:args.output=resolve_report_path(args.output or new_report_path("stt-benchmark", ".zip"))
    except ValueError as exc:parser.error(str(exc))
    if args.output.exists():parser.error("Файл отчёта уже существует")
    voice=args.voice_root.resolve(); base=voice/".venv/bin/python"
    if not base.is_file():parser.error("Existing voice venv missing")
    if args.corpus and args.archive:parser.error("Choose frozen corpus or archive")
    work=args.work_root.expanduser().resolve()
    if work.is_relative_to(ROOT):parser.error("Work directory must be outside checkout")
    work.mkdir(parents=True,exist_ok=True)
    folder=work/(time.strftime("%Y%m%d-%H%M%S")+"-"+os.urandom(3).hex())
    folder.mkdir()
    if args.corpus:
        corpus=args.corpus.resolve()
        data=json.loads((corpus/"corpus.json").read_text())
        cases=data["cases"]
        from stt_bench_corpus import pcm_from_wav
        for case in cases:
            path=(corpus/case["file"]).resolve()
            if not path.is_relative_to(corpus/"audio") or hashlib.sha256(pcm_from_wav(path.read_bytes())).hexdigest()!=case["sha256"]:
                raise ValueError("Frozen corpus hash mismatch")
    else:
        from stt_bench_corpus import build
        corpus=folder/"corpus"
        cases=build(corpus,args.archive,limit=args.archive_limit,voice_limit=args.voices)
    print("FROZEN CORPUS:",corpus,flush=True)
    shutil.copyfile(corpus/"corpus.json",folder/"corpus-manifest.json")
    engines=list(dict.fromkeys(args.engines))
    reports={}
    sync_json(folder/"manifest.json",{"engines":engines,"corpus_sha256":hashlib.sha256((corpus/"corpus.json").read_bytes()).hexdigest(),
              "corpus":str(corpus),"host":platform.platform(),"python":sys.version,"course_commit":subprocess.check_output(["git","-C",str(ROOT),"rev-parse","HEAD"],text=True).strip(),
              "voice_commit":subprocess.check_output(["git","-C",str(voice),"rev-parse","HEAD"],text=True).strip()})
    status=0
    for engine in engines:
        print("ENGINE:",engine,flush=True)
        log=folder/(engine+".log"); raw=folder/(engine+".jsonl")
        exit_code=None; error=None
        try:
            python=environment(ENGINES[engine],base,work/"envs",args.download,log)
            cmd=[str(python),"-u",str(ROOT/"scripts/stt_bench_worker.py"),"--backend",engine,
                 "--corpus",str(corpus),"--voice-root",str(voice),"--output",str(raw)]
            if args.download:cmd.append("--download")
            # Inherited credentials are unnecessary; prevent accidental
            # external API use. HF model downloads use public repositories.
            env={k:v for k,v in os.environ.items() if not k.endswith(("_API_KEY","_TOKEN"))}
            env.update(PYTHONPATH=str(ROOT),HF_HUB_DISABLE_TELEMETRY="1")
            if not args.download:env.update(HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1")
            else:
                env.pop("HF_HUB_OFFLINE",None);env.pop("TRANSFORMERS_OFFLINE",None)
            with log.open("a",encoding="utf-8") as err:
                exit_code=subprocess.run(cmd,stderr=err,env=env,timeout=args.engine_timeout,check=False).returncode
        except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as exc:
            error=type(exc).__name__+": "+str(exc)[:400]
        rows=read_rows(raw)
        output={r["id"]:r for r in rows if r.get("kind")=="result"}
        scored=[score(c,output.get(c["id"],{"status":"error","text":"","error":"missing result"})) for c in cases]
        metadata=next((r for r in rows if r.get("kind")=="engine"),{})
        complete=exit_code==0 and len(output)==len(cases) and any(r.get("kind")=="end" for r in rows)
        report={"complete":complete,"exit_code":exit_code,"error":error,"engine":metadata,
                "memory":next((r for r in reversed(rows) if r.get("kind")=="end"),{}),
                "cold_first":next((r for r in rows if r.get("kind")=="result"),None),
                "metrics":summarize(scored)}
        reports[engine]=report
        sync_json(folder/(engine+"-scored.json"),scored)
        sync_json(folder/"summary.json",{"scope":"synthetic diagnostic, not human pronunciation certification","engines":reports})
        print(engine,json.dumps(report["metrics"]["overall"],ensure_ascii=False),flush=True)
        if not complete or report["metrics"]["overall"]["engine_errors"]:status=2
    # Logs/transcripts only, not the hundreds of WAVs or package weights.
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(args.output,"x",compression=zipfile.ZIP_DEFLATED) as z:
        for file in sorted(folder.iterdir()):
            if file.is_file() and file.suffix in (".json",".jsonl",".log"):z.write(file,file.name)
    print("REPORT:",args.output,flush=True)
    return status

if __name__=="__main__":raise SystemExit(main())
