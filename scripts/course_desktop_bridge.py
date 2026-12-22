"""JSON-lines entry point for the native course beta; stdout is protocol only."""
import argparse
from contextlib import redirect_stdout,ExitStack
from dataclasses import replace
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import sys
import uuid
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--voice-root",type=Path,default=ROOT)
    parser.add_argument("--provider",choices=("deepseek","local"),default="deepseek")
    # Legacy launcher compatibility; the server's selected provider is authoritative.
    parser.add_argument("--share-transcript",action="store_true",help=argparse.SUPPRESS)
    parser.add_argument("--confirm",action="store_true")
    parser.add_argument("--profile-id")
    parser.add_argument("--level",default="A0",help="Select an authored course route; not an awarded level")
    parser.add_argument("--replay-phase")
    parser.add_argument("--replay-lesson")
    parser.add_argument("--remediation",action="store_true",help="Revalidate a recommended A0 lesson before isolated replay")
    parser.add_argument("--tts-voice",choices=tuple(f"{p}{i}" for p in ("M","F") for i in range(1,6)),default="M1")
    parser.add_argument("--tts-backend",choices=("supertonic","voxcpm2"),
                        default=os.environ.get("AI_TUTOR_TTS_BACKEND","supertonic"))
    parser.add_argument("--vox-voice",choices=("daniel-friendly","puck"),
                        default=os.environ.get("AI_TUTOR_VOX_VOICE","daniel-friendly"))
    parser.add_argument("--speech-speed",type=float,default=.95)
    parser.add_argument("--switch-pause",type=int,choices=(0,50,100),default=50)
    parser.add_argument("--remote-spool",type=Path,help=argparse.SUPPRESS)
    parser.add_argument("--tts-socket",type=Path,help=argparse.SUPPRESS)
    parser.add_argument("--tts-lease",help=argparse.SUPPRESS)
    parser.add_argument("--diagnostic-modality",choices=("text","hear","hear_action","say","hear_say","dialogue"))
    parser.add_argument("--diagnostic-resume-token",help=argparse.SUPPRESS)
    parser.add_argument("--diagnostic-task-id",help=argparse.SUPPRESS)
    parser.add_argument("--diagnostic",action="store_true",help="Independent written, receptive or spoken-content A0 check")
    parser.add_argument("--free-talk",action="store_true",help="Ungraded A0/A1/A2/B1/B2/C1 conversation using completed lesson topics")
    parser.add_argument("--auto-send",action="store_true",help="Optional automatic VAD endpoint; manual send is default")
    parser.add_argument("--silence-ms",type=int,choices=(1500,2500,4000),default=2500)
    parser.add_argument("--asset-root",type=Path)
    parser.add_argument("--reviewed-index",type=Path)
    parser.add_argument("--beta-run-dir",type=Path,help=argparse.SUPPRESS)
    parser.add_argument("--beta-session",type=int,default=1,help=argparse.SUPPRESS)
    parser.add_argument("--beta-budget",default="0.10",help=argparse.SUPPRESS)
    parser.add_argument("--beta-max-requests",type=int,default=60,help=argparse.SUPPRESS)
    parser.add_argument("--beta-cache-tutor-tts",action="store_true",help=argparse.SUPPRESS)
    args=parser.parse_args()
    if bool(args.tts_socket)!=bool(args.tts_lease) or (args.tts_socket and
            (args.remote_spool is None or args.tts_backend!="supertonic" or args.beta_run_dir is not None)):
        parser.error("Resident TTS requires a real LAN SuperTonic session")
    if args.beta_cache_tutor_tts and (args.beta_run_dir is None or args.remote_spool is None):
        parser.error("Synthetic remote run required for TTS cache")
    if (args.diagnostic_resume_token is not None or args.diagnostic_task_id is not None) and not args.diagnostic:
        parser.error("Diagnostic arguments require independent A0 diagnostic")
    if args.diagnostic and (args.level!="A0" or args.free_talk or args.replay_phase or args.replay_lesson or args.beta_run_dir is not None):
        parser.error("Independent mobile diagnostic requires A0 outside replay/free talk/beta")
    if args.free_talk and args.level not in ("A0","A1","A2","B1","B2","C1"):
        parser.error("Free conversation topics are currently authored only for A0/A1/A2/B1/B2/C1")
    if args.beta_run_dir is not None and args.level!="A0":
        parser.error("Synthetic voice beta is pinned to A0")
    if args.tts_backend not in ("supertonic","voxcpm2") or args.vox_voice not in ("daniel-friendly","puck"):
        parser.error("Unknown TTS backend or Vox voice")
    # Both approved Vox references are male; keep fallback narrator agreement.
    if args.tts_backend=="voxcpm2":args.tts_voice="M1"
    beta_dir=None
    if args.beta_run_dir is not None:
        from decimal import Decimal,InvalidOperation
        from voice_beta_journal import run_directory
        try:
            beta_dir=run_directory(args.beta_run_dir)
            if beta_dir.is_relative_to(ROOT):raise ValueError("Synthetic run must be outside the repository")
            budget=Decimal(args.beta_budget)
            if (not budget.is_finite() or not Decimal("0.001")<=budget<=Decimal("5")
                    or not 1<=args.beta_session<=1000 or not 3<=args.beta_max_requests<=3000
                    or args.provider!="deepseek" or args.profile_id is not None):
                raise ValueError("Invalid synthetic beta limits")
            if args.remote_spool is not None and args.remote_spool.resolve()!=beta_dir/"spool":
                raise ValueError("Synthetic spool must stay inside the run directory")
        except (ValueError,OSError,InvalidOperation) as exc:
            parser.error(str(exc))
    if bool(args.replay_phase)!=bool(args.replay_lesson) or (args.replay_lesson and (args.free_talk or beta_dir is not None)):
        parser.error("Replay requires both a completed lesson and phase, outside beta/free talk")
    if args.remediation and (args.level!="A0" or not args.replay_lesson or not args.profile_id or args.diagnostic):
        parser.error("Remediation requires an active A0 profile and recommended lesson")
    if not .8<=args.speech_speed<=1.3:parser.error("Speech speed must be .8–1.3")
    from course.desktop_protocol import ProtocolWriter
    emit=ProtocolWriter(sys.stdout)
    from course.provider_selection import CourseProvider,ClosedDiagnosticProvider,read_deepseek_key
    key=None
    if args.provider=="deepseek" and not args.diagnostic:
        key=read_deepseek_key(ROOT/".env")
        if not key:
            emit({"event":"error","text":"DeepSeek нужен ключ DEEPSEEK_API_KEY в локальном .env или окружении."})
            return 1
    # Libraries may print progress to stdout; keep it off the wire.
    with redirect_stdout(sys.stderr),ExitStack() as stack:
        from course_voice_io import enable_voice_checkout,capture_limit_seconds,VoiceBranchIO,LocalPracticeRenderer
        from course.course_session import CourseSession
        from course.lesson_planner import select_guided_phase
        from course.reviewed_audio import ReviewedAudio
        from course.synthesized_audio import SynthesizedPracticeAudio
        from course.voice_practice import FORMATIVE_CAPABILITIES
        from course.pilot import PILOT_CAPABILITIES
        from course.beta_report import BetaReport
        from course.desktop_protocol import DesktopPort,SessionControl
        from course.desktop_lesson import DesktopLesson
        from run_course_pilot import play_wav
        try:
            os.environ["HF_HUB_OFFLINE"]="1"
            os.environ["TRANSFORMERS_OFFLINE"]="1"
            voice_root=enable_voice_checkout(args.voice_root)
            from course_recorder import MAX_SECONDS
            limit=MAX_SECONDS
            from ai_tutor.config import Config
            from ai_tutor.audio import interruption
            if bool(args.asset_root)!=bool(args.reviewed_index):
                raise ValueError("Both audio paths required")
            audio=ReviewedAudio(ROOT/"course",args.asset_root,json.loads(args.reviewed_index.read_bytes())) if args.reviewed_index else None
            resident=None
            if args.tts_socket:
                from course_tts_service import ResidentClient
                resident=ResidentClient(args.tts_socket,args.tts_lease,check=interruption.check)
            synthesized=SynthesizedPracticeAudio(ROOT/"course",resident.practice if resident else LocalPracticeRenderer())
            caps=(*PILOT_CAPABILITIES,*FORMATIVE_CAPABILITIES,"a0_spoken_content") if args.diagnostic else (*PILOT_CAPABILITIES,*FORMATIVE_CAPABILITIES)
            from course.ui_catalog import DB_NAME
            db=beta_dir/"learner.sqlite" if beta_dir is not None else ROOT/"data"/DB_NAME
            if db.resolve()==Config().db.resolve():
                raise ValueError("Cannot use app database")
            from course.session_lock import session_lock
            stack.enter_context(session_lock(db))
            session=CourseSession(db,ROOT/"course",allow_draft=True,capabilities=caps,audio=audio,synthesized_audio=synthesized,
                                  formative_voice=True,capture_limit_seconds=limit)
            from course.ui_profiles import active_profile,mutate,list_profiles,DEFAULT_PROFILE
            if beta_dir is not None:
                current,rows=list_profiles(session)
                if (current is None and not rows) or (current==DEFAULT_PROFILE and len(rows)==1):
                    mutate(session,"create",name="Synthetic Voice Beta")
                profile=active_profile(session)
                if not any(r["id"]==profile and r["name"]=="Synthetic Voice Beta" for r in list_profiles(session)[1]):
                    raise ValueError("Unexpected beta profile")
            else:
                profile=active_profile(session,args.profile_id)
                if args.profile_id is not None:
                    _,rows=list_profiles(session)
                    if not any(r["id"]==profile and r["study_level"]==args.level for r in rows):
                        raise ValueError("Уровень изменился. Обнови экран.")
            closed_diagnostic=False
            diagnostic_task=None
            if not args.diagnostic:
                session.require_mobile_a0_check_closed(profile)
            else:
                from course.a0_diagnostic_runner import task_requires_model
                # Bind the actual task under the same lock as presentation.
                # A stale LAN request must not open a different task or
                # switch from a closed task to one requiring a model.
                if args.profile_id is not None or args.diagnostic_resume_token is not None:
                    mobile=session.validate_mobile_a0_start(profile,expected_modality=args.diagnostic_modality,
                                                    resume_token=args.diagnostic_resume_token)
                else:
                    mobile=session.a0_assessment(profile)["mobile_executor"]
                    if args.diagnostic_modality is not None and mobile.get("modality")!=args.diagnostic_modality:
                        raise ValueError("Тип проверки изменился. Обнови прогресс.")
                diagnostic_task=session.mobile_a0_task_id(profile,mobile)
                if args.diagnostic_task_id is not None and diagnostic_task!=args.diagnostic_task_id:
                    raise ValueError("Проверка изменилась. Обнови прогресс.")
                closed_diagnostic=not task_requires_model(diagnostic_task)
                if not closed_diagnostic and args.provider=="deepseek":
                    key=read_deepseek_key(ROOT/".env")
                    if not key:
                        raise ValueError("DeepSeek нужен ключ DEEPSEEK_API_KEY в локальном .env или окружении.")
            if args.replay_lesson:
                from course.ui_catalog import completed_replay_lesson,completed_remediation_lesson
                import tempfile
                if args.remediation:
                    completed_remediation_lesson(session,profile,args.level,args.replay_phase,args.replay_lesson)
                else:
                    completed_replay_lesson(session,args.level,args.replay_phase,args.replay_lesson)
                # A fresh temporary database, not a copy of private history.
                # All observations/adaptation/vocabulary stay isolated.
                temporary=stack.enter_context(tempfile.TemporaryDirectory(prefix="ai-tutor-replay-",dir=args.remote_spool))
                replay_db=Path(temporary)/"replay.sqlite"
                session=CourseSession(replay_db,ROOT/"course",allow_draft=True,capabilities=caps,audio=audio,
                                      synthesized_audio=synthesized,formative_voice=True,capture_limit_seconds=limit)
                session.practice.disposable_replay=True
                mutate(session,"create",name="Повторение урока",level=args.level)
                profile=active_profile(session)
                phase=args.replay_phase
            else:
                phase=select_guided_phase(session.practice,profile,args.level)
            config=replace(Config(),tts_backend="supertonic",tts_voice=args.tts_voice,tts_switch_pause=args.switch_pause/1000,stt_backend="whisper")
            port=DesktopPort(sys.stdin,emit,interrupt=interruption.request)
            emit.bind_disconnect(lambda:port.receive({"action":"finish"}))
            remote=None
            if args.remote_spool:
                from course_remote_audio import RemoteAudio
                remote=RemoteAudio(port,args.remote_spool,limit,args.auto_send,args.silence_ms)
                play_wav=remote.play_wav
            def wait_for_model_retry(delay):
                emit({"event":"notice","text":"Повторяем запрос к DeepSeek…"})
                port.wait_before_retry(delay)
            Provider=CourseProvider
            capture_observer=None
            beta_journal=None
            provider_options={}
            if beta_dir is not None:
                from voice_beta_journal import Journal,sync_bytes,wav_bytes
                beta_journal=Journal(beta_dir/f"provider-{args.beta_session:03d}.jsonl",key)
                capture_journal=Journal(beta_dir/f"capture-{args.beta_session:03d}.jsonl",key)
                capture_count=0
                audio_dir=beta_dir/"audio"
                audio_dir.mkdir(exist_ok=True)
                def capture_observer(pcm):
                    nonlocal capture_count
                    capture_count+=1
                    file=None
                    if pcm:
                        file=f"captured-{args.beta_session:03d}-{capture_count:05d}.wav"
                        sync_bytes(audio_dir/file,wav_bytes(pcm))
                    capture_journal.write("capture",task=lesson.current_task,file=file,
                                          samples=len(pcm)//2 if pcm else 0)
                class TracedProvider(CourseProvider):
                    beta_call=0
                    def _prepared_context(self,user,metadata):
                        beta_journal.write("prepared",call=self.beta_call,user=user,context=metadata)
                    def evaluate(self,system,user,schema,*,retry=True):
                        before=self.request_counts()["deepseek"]
                        if before+(3 if retry else 1)>args.beta_max_requests:
                            beta_journal.write("request_limit",attempts=before)
                            raise SessionControl("beta_request_limit")
                        self.beta_call+=1
                        seq=self.beta_call
                        beta_journal.write("request",call=seq,task=lesson.current_task,
                                           user=user,schema=schema)
                        try:
                            raw=super().evaluate(system,user,schema,retry=retry)
                            beta_journal.write("response",call=seq,raw=raw)
                            return raw
                        except BaseException as exc:
                            beta_journal.write("provider_error",call=seq,error_type=type(exc).__name__)
                            raise
                        finally:
                            beta_journal.write("usage",call=seq,
                                attempts=self.request_counts(),usage=self.usage())
                Provider=TracedProvider
                provider_options={"budget":args.beta_budget}
            if closed_diagnostic:
                provider=ClosedDiagnosticProvider()
            else:
                from ai_tutor.inference.provider import create_provider
                provider=Provider(Config(deepseek_api_key=key),create_provider,selected=args.provider,
                                  cloud_allowed=args.provider=="deepseek" and bool(key),
                                  wait_before_retry=wait_for_model_retry,**provider_options)
            port.start()
            name="desktop-llm-pedagogy-"+datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")+"-"+uuid.uuid4().hex[:8]+".jsonl"
            path=beta_dir/f"metrics-{args.beta_session:03d}.jsonl" if beta_dir is not None else ROOT/"reports"/"live"/name
            Report=BetaReport
            if beta_dir is not None:
                class TracedBetaReport(BetaReport):
                    def event(self,stage,status,**fields):
                        super().event(stage,status,**fields)
                        if stage=="guided_step":
                            emit({"event":"beta_step","task_id":fields.get("task_id"),"status":status,
                                  "assisted":fields.get("assisted")})
                Report=TracedBetaReport
            report=Report(path,session.practice.course,args.level,phase,db=db)
            stack.callback(report.close)
            if remote is not None and beta_dir is None:
                # The ordinary local report gets scalar signal observations
                # only. No raw audio retention, no added model call, no
                # interference with recognition if optional diagnostics fail.
                def capture_observer(pcm):
                    try:
                        report.record_capture_signal(pcm)
                    except Exception:
                        pass
            def write_usage():
                report.record_usage(provider.request_counts(),provider.usage())
            stack.callback(write_usage)
            emit({"event":"report","path":str(path)})
            class LazyIO:
                def __init__(self):
                    self.inner=None
                def get(self):
                    if self.inner is None:
                        lesson.status("loading")
                        self.inner=VoiceBranchIO(config,read=self.read,write=self.write,
                          measure=self.measure,on_transcript=self.transcript,confirm_always=args.confirm,speed=args.speech_speed,
                          beta_silence_ms=args.silence_ms,auto_retry_uncertain=True,
                          manual_port=None if args.auto_send or remote else port,
                          remote_capture=remote.capture if remote else None,
                          remote_player=remote.player if remote else None,capture_observer=capture_observer,
                          vad_ready=(lambda:emit({'event':'beta_vad_ready'})) if beta_dir is not None and args.auto_send and remote is None else None,
                          tts_backend=args.tts_backend,vox_voice=args.vox_voice,
                          beta_tts_cache=beta_dir/"cache"/"tutor-vox" if args.beta_cache_tutor_tts else None,
                          tts_notice=lambda text:emit({"event":"notice","text":text}),
                          resident_client=resident,resident_play=remote.play_wav if resident else None)
                    return self.inner
                def measure(self,stage,operation):
                    interruption.begin()
                    try:
                        port.checkpoint()
                        return lesson.measure(stage,operation)
                    finally:
                        interruption.end()
                def read(self,_):
                    action,text=port.ask("confirm",("confirm","discard"),text=self.last_text)
                    return text if action=="confirm" and text.strip() else "/discard"
                def write(self,text):
                    if text.startswith(("Неуверенное распознавание","Распознавание временно недоступно","Не удалось уверенно разобрать речь")):
                        emit({"event":"notice","text":text})
                def transcript(self,text,automatic):
                    # Only seed the confirmation request. Do not attribute
                    # an ASR hypothesis to the learner before acceptance.
                    self.last_text=text
                    if beta_dir is not None:
                        # Synthetic ASR metrics must still measure the raw
                        # hypothesis, not a human-edited or accepted answer.
                        emit({"event":"beta_transcript_candidate","text":text,"automatic":automatic})
                def speak(self,text):
                    self.get().speak(text)
                def speak_hidden(self,text):
                    self.get().speak_hidden(text)
                def prefetch(self,texts):
                    if resident and texts:
                        self.get().prefetch(texts)
                @property
                def capture_status(self):
                    return self.inner.capture_status if self.inner else "idle"
                def set_guided_capture(self,short,*,active=True):
                    inner=self.get()
                    inner.guided_short=short
                    inner.guided_active=active
                def set_guided_spelling(self,enabled):
                    self.get().guided_spelling=enabled
                def capture(self):
                    result=self.get().capture()
                    if beta_dir is not None:
                        emit({"event":"beta_capture_result","status":self.capture_status,
                              "has_sample":result is not None})
                    return result
                def capture_diagnostic(self):
                    return self.get().capture(diagnostic=True)
                def capture_interactive(self,*,allow_text=False,allow_question=False):
                    if remote is None:
                        return self.capture()
                    return self.get().capture(allow_text=allow_text,allow_question=allow_question)
                def close(self):
                    if self.inner:
                        inner,self.inner=self.inner,None
                        inner.close()
            io=LazyIO()
            stack.callback(io.close)
            lesson=DesktopLesson(session,provider,io,port,profile=profile,level=args.level,phase=phase,report=report,play=play_wav,hands_free=True,tutor_voice=args.tts_voice)
            lesson.replay_lesson=args.replay_lesson
            lesson.free_followup=not args.free_talk and not args.replay_lesson and not args.diagnostic
            if args.diagnostic:
                from course.a0_diagnostic_desktop import run
                run(lesson,expected_modality=args.diagnostic_modality,expected_task_id=diagnostic_task)
            elif args.free_talk:
                from course.free_talk_desktop import FreeTalkDesktop
                FreeTalkDesktop(lesson).run()
            else:
                lesson.run()
        except SessionControl:
            emit({"event":"phase","phase":"finished"})
        except Exception as exc:
            emit({"event":"error","text":"Ошибка запуска: "+type(exc).__name__+". Проверь локальные модели, ключ и окружение."})
            import traceback
            traceback.print_exc(file=sys.stderr)
            return 1
    return 0
if __name__=="__main__":
    raise SystemExit(main())
