"""Experimental V2 text/listening and level-aware speech pilot.

Run on the Mac with explicit DeepSeek opt-in or cached local Gemma. No V1 writes.
For speech, pass --voice-app-root .; acoustic credit requires actual human review.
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
    p.add_argument("--phase",help="Limit practice to one authored phase, e.g. a0.phase.01")
    p.add_argument("--report",type=Path,help="New private JSONL beta timing/result report, no response text or audio")
    p.add_argument("--asset-root",type=Path)
    p.add_argument("--reviewed-index",type=Path)
    p.add_argument("--model",default="gemma-12b-q4",help="Local backup model")
    p.add_argument("--provider",choices=("deepseek","local"),default="local",
                   help="Explicit cloud opt-in: --provider deepseek sends task/answer text to DeepSeek")
    p.add_argument("--allow-cloud",action="store_true",help="Allow switching from local to DeepSeek during this session")
    p.add_argument("--deepseek-budget",default="1.00",help="Estimated cloud session budget in USD")
    p.add_argument("--voice-app-root",type=Path,help="Корень голосового runtime, например .")
    p.add_argument("--human-reviewer",help="Optional named human reviewer for voice tasks; otherwise formative feedback only")
    p.add_argument("--preflight",action="store_true",help="Report readiness without loading a model or creating a persistent learner DB")
    p.add_argument("--max-reviews",type=int,default=12)
    p.add_argument("--max-new-targets",type=int,default=6)
    p.add_argument("--max-text-drills",type=int,help="Text presentation cap; voice pilot default 6")
    args=p.parse_args()
    if args.report and args.preflight:
        p.error("Preflight does not create beta reports")
    if args.human_reviewer and not args.voice_app_root:
        p.error("Для голосовой проверки укажи --voice-app-root .")
    formative=bool(args.voice_app_root and not args.human_reviewer)
    if bool(args.asset_root)!=bool(args.reviewed_index):
        p.error("Supply both --asset-root and --reviewed-index")
    if args.db.resolve()==(ROOT/"data/tutor.db").resolve():
        p.error("Use a dedicated V2 DB, not the existing application DB")
    os.environ["HF_HUB_OFFLINE"]="1"
    os.environ["TRANSFORMERS_OFFLINE"]="1"
    from course.course_session import CourseSession
    from course.reviewed_audio import ReviewedAudio
    from course.synthesized_audio import SynthesizedPracticeAudio
    from course.pilot import PilotPractice,PILOT_CAPABILITIES,readiness
    from course.voice_practice import VoicePractice,VOICE_CAPABILITIES,FORMATIVE_CAPABILITIES
    from course.presentation import TeachingPresentation
    from course.voice_policy import policy
    audio=ReviewedAudio(ROOT/"course",args.asset_root,json.loads(args.reviewed_index.read_bytes())) if args.reviewed_index else None
    caps=PILOT_CAPABILITIES if audio or args.voice_app_root else ("written_response",)
    synthesized=None
    if args.voice_app_root:
        caps=(*caps,*(FORMATIVE_CAPABILITIES if formative else VOICE_CAPABILITIES))
    capture_limit=None
    if args.voice_app_root:
        from course_voice_io import enable_voice_checkout,VoiceBranchIO,human_review,capture_limit_seconds,LocalPracticeRenderer
        try:
            root=enable_voice_checkout(args.voice_app_root)
            capture_limit=capture_limit_seconds(root)
            synthesized=SynthesizedPracticeAudio(ROOT/"course",LocalPracticeRenderer())
        except (ValueError,OSError,SyntaxError) as exc:
            p.error(str(exc))
    if args.preflight:
        with tempfile.TemporaryDirectory() as d:
            s=CourseSession(Path(d)/"preflight.sqlite",ROOT/"course",allow_draft=True,capabilities=caps,audio=audio,synthesized_audio=synthesized,formative_voice=formative,capture_limit_seconds=capture_limit)
            print(json.dumps(readiness(s,args.level,args.phase),ensure_ascii=False,indent=2))
        return 0
    from ai_tutor.config import Config,MODELS
    from ai_tutor.inference.provider import create_provider
    if args.db.resolve()==Config().db.resolve():
        p.error("Use a dedicated V2 DB, not the configured application DB")
    if args.model not in MODELS:
        p.error("Unknown cached local model")
    s=CourseSession(args.db,ROOT/"course",allow_draft=True,capabilities=caps,audio=audio,synthesized_audio=synthesized,formative_voice=formative,capture_limit_seconds=capture_limit)
    if args.phase is not None:
        s.practice.course.phase_outcomes(args.level,args.phase)
    from course_provider import CourseProvider
    cloud_allowed=args.allow_cloud or args.provider=="deepseek"
    provider=CourseProvider(Config(),create_provider,selected=args.provider,local_model=args.model,
                            budget=args.deepseek_budget,cloud_allowed=cloud_allowed)
    if cloud_allowed:
        print("DeepSeek: в облачном режиме отправляются условие, критерий, текст ответа или роль и транскрипт текущего диалога. Звук и история других занятий не отправляются.")
    print("Текущий провайдер:",provider.reviewer)
    from course.beta_report import BetaReport
    report=BetaReport(args.report,s.practice.course,args.level,args.phase,db=args.db) if args.report else None
    current_task=None
    def measure(stage,operation):
        if report is None:
            return operation()
        return report.measure(stage,operation,task_id=current_task,
                              provider=provider.reviewer if stage=="provider" else None)
    def evaluate(system,user,schema):
        return measure("provider",lambda:provider.evaluate(system,user,schema))
    def event(stage,status,**fields):
        if report is not None:
            report.event(stage,status,task_id=current_task,**fields)
    def playback(raw):
        return measure("audio_playback",lambda:play_wav(raw))
    pilot=PilotPractice(s,evaluate,allow_supervised_voice=bool(args.voice_app_root))
    teaching=TeachingPresentation(s.practice.course)
    voice=None
    voice_io=None
    if args.voice_app_root:
        from dataclasses import replace
        voice=VoicePractice(s.practice,evaluate)
        voice_config=replace(Config(),tts_backend="supertonic",tts_voice="M1",tts_switch_pause=.05,stt_backend="whisper")
    started=datetime.now(timezone.utc)
    conversation_first=bool(voice and args.domain is None)
    drill_cap=args.max_text_drills if args.max_text_drills is not None else (6 if conversation_first else None)
    print("V2 — экспериментальная практика. "+("Голосовая практика: обратная связь по смыслу, произношение не засчитывается." if formative else "Голосовые задания оценивает человек, не STT." if voice else "Речь пока вне этого запуска.")+" Экзамены отдельно.")
    print("Команды: /quit — выйти; /skip — без оценки; /replay — повторить запись; /local — Gemma; /deepseek — Flash; /usage — расходы.")
    try:
        while True:
            current_task=None
            action=pilot.plan(args.profile,args.level,args.domain,started_at=started,max_reviews=args.max_reviews,max_new_targets=args.max_new_targets,
                              conversation_first=conversation_first,max_text_drills=drill_cap,phase=args.phase)
            kind=action["action"]
            if kind=="teach":
                guide=teaching.for_action(action)
                print("\n"+guide["title"])
                for line in guide["lines"]:
                    print(line)
                if voice:
                    if voice_io is None:
                        voice_io=VoiceBranchIO(voice_config,speed=policy(args.level)["speed"],measure=measure)
                    try:
                        measure("tts",lambda:voice_io.io.speak_many(guide["lines"]))
                    except Exception as exc:
                        print("Не удалось озвучить объяснение:",type(exc).__name__)
                        return 1
                while True:
                    choice=input("Enter — практика; /more — подробнее; /quit — выйти: ").strip()
                    if choice=="/quit":
                        return 0
                    if choice=="/more":
                        if not guide["details"]:
                            print("Основное объяснение уже показано.")
                        else:
                            for line in guide["details"]:
                                print(line)
                            if voice:
                                measure("tts",lambda:voice_io.io.speak_many(guide["details"]))
                        continue
                    if choice=="":
                        break
                s.practice.mark_taught(args.profile,action["target"])
                event("teach","completed")
                continue
            if kind not in ("practice","review_due","resume"):
                print("Следующее действие:",kind,action.get("reason",""))
                if kind=="resolve_phase_attempt":
                    print("Сначала заверши сохранённую попытку вне этого этапа; запусти без --phase.")
                print("Прогресс этапов:",json.dumps(s.snapshot(args.profile)["trajectory"][args.level],ensure_ascii=False))
                return 0
            attempt=s.practice.present(args.profile,action["target"])
            task=attempt["task"]
            aid=attempt["attempt_id"]
            current_task=task["id"]
            event("present","resumed" if kind=="resume" else "presented",repeated=bool(attempt.get("previously_presented")))
            contract=s.practice.contracts.get(task["id"])
            if contract and not s.practice.task_readiness(task["id"])["ready"]:
                print("Для продолжения необходим голосовой адаптер. Попытка сохранена.")
                return 1
            if task.get("stimulus"):
                print("\n"+task["stimulus"])
            print("\n"+task["prompt"])
            options=task.get("options",[])
            for i,v in enumerate(options,1):
                print(f"{i}. {v}")
            if contract and contract["clip_id"]:
                pilot.playback(args.profile,aid,playback)
            if contract and "speech_recording" in contract["requirements"]:
                if voice is None:
                    print("Голосовая попытка сохранена; запусти голосовой режим.")
                    return 1
                if voice_io is None:
                    voice_io=VoiceBranchIO(voice_config,speed=policy(args.level)["speed"],measure=measure)
                try:
                    voice_io.speak(task["prompt"])
                    result=voice.run(args.profile,aid,voice_io,
                                     reviewer=provider.reviewer if formative else "human:"+args.human_reviewer,
                                     review=None if formative else lambda payload:human_review(payload,play_wav),
                                     formative=formative)
                    event("voice_attempt","recorded" if result.get("recorded") else "pending",rating=result.get("rating"),assisted=result.get("assisted"))
                    if formative and result.get("recorded"):
                        print(result["feedback_ru"])
                        print("Произношение не оценено; продолжим.")
                        voice_io.speak(result["feedback_ru"])
                    else:
                        print(result)
                except Exception as exc:
                    print("Голосовая попытка не оценена:",type(exc).__name__)
                    event("voice_attempt","error")
                    result={"recorded":False}
                finally:
                    voice_io.close()
                if not result.get("recorded"):
                    choice=input("/local или /deepseek — сменить модель и продолжить, /skip — без оценки, Enter — выйти: ").strip()
                    if choice in ("/local","/deepseek"):
                        try:
                            provider.select(choice[1:])
                            event("provider_switch","ok",provider=provider.reviewer)
                        except ValueError as exc:
                            print(str(exc))
                            return 1
                        continue
                    if choice=="/skip":
                        s.abandon_practice(args.profile,aid)
                        event("skip","skipped")
                        continue
                    return 1
                continue
            while True:
                response=input("> ").strip()
                if response=="/quit":
                    return 0
                if response in ("/local","/deepseek"):
                    try:
                        provider.select(response[1:])
                        event("provider_switch","ok",provider=provider.reviewer)
                        print("Текущий провайдер:",provider.reviewer)
                    except ValueError as exc:
                        print(str(exc))
                    continue
                if response=="/usage":
                    print(json.dumps(provider.usage(),ensure_ascii=False))
                    continue
                if response=="/skip":
                    s.abandon_practice(args.profile,aid)
                    event("skip","skipped")
                    break
                if response=="/replay":
                    if contract and contract["clip_id"]:
                        pilot.playback(args.profile,aid,playback)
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
                event("answer","recorded" if grade.get("recorded") else "ungraded",rating=grade.get("rating"),assisted=grade.get("assisted"))
                if grade.get("recorded"):
                    print(grade.get("feedback_ru","Наблюдение записано."))
                    break
                print("Оценка не получена:",grade.get("reason","unknown"),"— ответ не засчитан. Можно повторить или /skip.")
        return 0
    finally:
        if report is not None:
            report.close()

if __name__=="__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nПопытка сохранена. Можно продолжить позже.")
        raise SystemExit(130)
