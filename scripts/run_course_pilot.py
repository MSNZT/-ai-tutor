"""Experimental text/listening V2 pilot, separate from the existing voice app.

Run on the Mac with explicit DeepSeek opt-in or cached local Gemma. No V1 writes.
Speech tasks stay blocked; this is deliberately not the full A0 pilot.
"""
import argparse
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

def play_wav(raw):
    with tempfile.TemporaryDirectory() as d:
        path=Path(d)/"play.wav"
        path.write_bytes(raw)
        subprocess.run(["afplay",str(path)],check=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,required=True,help="Dedicated V2 learner SQLite DB")
    p.add_argument("--profile",default="personal-pilot")
    p.add_argument("--level",choices=("A0","A1","A2","B1","B2","C1"),default="A0")
    p.add_argument("--domain")
    p.add_argument("--asset-root",type=Path)
    p.add_argument("--reviewed-index",type=Path)
    p.add_argument("--model",default="gemma-12b-q4",help="Local backup model")
    p.add_argument("--provider",choices=("deepseek","local"),default="local",
                   help="Explicit cloud opt-in: --provider deepseek sends task/answer text to DeepSeek")
    p.add_argument("--allow-cloud",action="store_true",help="Allow switching from local to DeepSeek during this session")
    p.add_argument("--deepseek-budget",default="1.00",help="Estimated cloud session budget in USD")
    p.add_argument("--preflight",action="store_true",help="Report readiness without loading a model or creating a persistent learner DB")
    p.add_argument("--max-reviews",type=int,default=12)
    p.add_argument("--max-new-targets",type=int,default=6)
    args=p.parse_args()
    if bool(args.asset_root)!=bool(args.reviewed_index):
        p.error("Supply both --asset-root and --reviewed-index")
    if args.db.resolve()==(ROOT/"data/tutor.db").resolve():
        p.error("Use a dedicated V2 DB, not the existing application DB")
    os.environ["HF_HUB_OFFLINE"]="1"
    os.environ["TRANSFORMERS_OFFLINE"]="1"
    from course.course_session import CourseSession
    from course.reviewed_audio import ReviewedAudio
    from course.pilot import PilotPractice,PILOT_CAPABILITIES,readiness
    audio=ReviewedAudio(ROOT/"course",args.asset_root,json.loads(args.reviewed_index.read_bytes())) if args.reviewed_index else None
    caps=PILOT_CAPABILITIES if audio else ("written_response",)
    if args.preflight:
        with tempfile.TemporaryDirectory() as d:
            s=CourseSession(Path(d)/"preflight.sqlite",ROOT/"course",allow_draft=True,capabilities=caps,audio=audio)
            print(json.dumps(readiness(s,args.level),ensure_ascii=False,indent=2))
        return 0
    from ai_tutor.config import Config,MODELS
    from ai_tutor.inference.provider import create_provider
    if args.db.resolve()==Config().db.resolve():
        p.error("Use a dedicated V2 DB, not the configured application DB")
    if args.model not in MODELS:
        p.error("Unknown cached local model")
    s=CourseSession(args.db,ROOT/"course",allow_draft=True,capabilities=caps,audio=audio)
    from course_provider import CourseProvider
    cloud_allowed=args.allow_cloud or args.provider=="deepseek"
    provider=CourseProvider(Config(),create_provider,selected=args.provider,local_model=args.model,
                            budget=args.deepseek_budget,cloud_allowed=cloud_allowed)
    if cloud_allowed:
        print("DeepSeek: при выборе облачного режима условие, критерий и текст ответа отправляются в API. Звук и полная история не отправляются.")
    print("Текущий провайдер:",provider.reviewer)
    pilot=PilotPractice(s,provider.evaluate)
    started=datetime.now(timezone.utc)
    print("V2 — экспериментальная письменная практика и аудирование. Речь и экзамены пока вне этого запуска.")
    print("Команды: /quit — выйти; /skip — без оценки; /replay — повторить запись; /local — Gemma; /deepseek — Flash; /usage — расходы.")
    while True:
        action=pilot.plan(args.profile,args.level,args.domain,started_at=started,max_reviews=args.max_reviews,max_new_targets=args.max_new_targets)
        kind=action["action"]
        if kind=="teach":
            lesson=action["lesson"]
            print("\n"+lesson["title"])
            print(lesson["instructions"])
            for step in lesson.get("steps",[]):
                print(json.dumps(step,ensure_ascii=False))
            for sense in lesson.get("senses",[]):
                print(sense["expression"],"—",sense["meaning_ru"],"\n",sense["example"])
            if input("Enter — перейти к практике; /quit — выйти: ").strip()=="/quit":
                return 0
            s.practice.mark_taught(args.profile,action["target"])
            continue
        if kind not in ("practice","review_due","resume"):
            print("Следующее действие:",kind,action.get("reason",""))
            print("Прогресс этапов:",json.dumps(s.snapshot(args.profile)["trajectory"][args.level],ensure_ascii=False))
            return 0
        attempt=s.practice.present(args.profile,action["target"])
        task=attempt["task"]
        aid=attempt["attempt_id"]
        contract=s.practice.contracts.get(task["id"])
        if contract and set(contract["requirements"])-set(PILOT_CAPABILITIES)-{"reviewed_audio"}:
            print("Для продолжения необходим голосовой адаптер. Попытка сохранена.")
            return 1
        if task.get("stimulus"):
            print("\n"+task["stimulus"])
        print("\n"+task["prompt"])
        options=task.get("options",[])
        for i,v in enumerate(options,1):
            print(f"{i}. {v}")
        if contract and contract["clip_id"]:
            pilot.playback(args.profile,aid,play_wav)
        while True:
            response=input("> ").strip()
            if response=="/quit":
                return 0
            if response in ("/local","/deepseek"):
                try:
                    provider.select(response[1:])
                    print("Текущий провайдер:",provider.reviewer)
                except ValueError as exc:
                    print(str(exc))
                continue
            if response=="/usage":
                print(json.dumps(provider.usage(),ensure_ascii=False))
                continue
            if response=="/skip":
                s.abandon_practice(args.profile,aid)
                break
            if response=="/replay":
                if contract and contract["clip_id"]:
                    pilot.playback(args.profile,aid,play_wav)
                else:
                    print("В этом задании нет записи.")
                continue
            if options:
                if not response.isdigit() or not 1<=int(response)<=len(options):
                    print("Выбери номер варианта.")
                    continue
                response=options[int(response)-1]
            if contract and "action_response" in contract["requirements"]:
                if response not in ("1","2","3"):
                    print("Выбери действие 1, 2 или 3 в порядке условия.")
                    continue
                response=int(response)-1
            if not response:
                continue
            grade=pilot.answer(args.profile,aid,response,reviewer=provider.reviewer)
            if grade.get("recorded"):
                print(grade.get("feedback_ru","Наблюдение записано."))
                break
            print("Оценка не получена:",grade.get("reason","unknown"),"— ответ не засчитан. Можно повторить или /skip.")
    return 0
if __name__=="__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nПопытка сохранена. Можно продолжить позже.")
        raise SystemExit(130)
