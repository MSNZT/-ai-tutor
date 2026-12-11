"""JSON-lines entry point for the native course beta; stdout is protocol only."""
import argparse
from contextlib import redirect_stdout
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
    parser.add_argument("--voice-root",type=Path,required=True)
    parser.add_argument("--provider",choices=("deepseek","local"),default="deepseek")
    parser.add_argument("--confirm",action="store_true")
    parser.add_argument("--auto-send",action="store_true",help="Optional automatic VAD endpoint; manual send is default")
    parser.add_argument("--silence-ms",type=int,choices=(1500,2500,4000),default=2500)
    parser.add_argument("--asset-root",type=Path)
    parser.add_argument("--reviewed-index",type=Path)
    args=parser.parse_args()
    protocol=sys.stdout
    def emit(row):
        print(json.dumps(row,ensure_ascii=False),file=protocol,flush=True)
    # Libraries may print progress to stdout; keep it off the wire.
    with redirect_stdout(sys.stderr):
        from course_voice_io import enable_voice_checkout,capture_limit_seconds,VoiceBranchIO
        from course.course_session import CourseSession
        from course.lesson_planner import select_guided_phase
        from course.reviewed_audio import ReviewedAudio
        from course.voice_practice import FORMATIVE_CAPABILITIES
        from course.pilot import PILOT_CAPABILITIES
        from course.beta_report import BetaReport
        from course.desktop_protocol import DesktopPort,SessionControl
        from course.desktop_lesson import DesktopLesson
        from course.provider_selection import CourseProvider
        from run_course_pilot import play_wav
        try:
            os.environ["HF_HUB_OFFLINE"]="1"
            os.environ["TRANSFORMERS_OFFLINE"]="1"
            voice_root=enable_voice_checkout(args.voice_root)
            from course_recorder import MAX_SECONDS
            limit=MAX_SECONDS
            from ai_tutor.config import Config
            from ai_tutor.inference.provider import create_provider
            from ai_tutor.audio import interruption
            if bool(args.asset_root)!=bool(args.reviewed_index):
                raise ValueError("Both audio paths required")
            audio=ReviewedAudio(ROOT/"course",args.asset_root,json.loads(args.reviewed_index.read_bytes())) if args.reviewed_index else None
            caps=(*(PILOT_CAPABILITIES if audio else ("written_response",)),*FORMATIVE_CAPABILITIES)
            db=ROOT/"data"/"course-beta-desktop-45.sqlite"
            if db.resolve()==Config().db.resolve():
                raise ValueError("Cannot use app database")
            session=CourseSession(db,ROOT/"course",allow_draft=True,capabilities=caps,audio=audio,
                                  formative_voice=True,capture_limit_seconds=limit)
            profile="personal-guided-v1"
            phase=select_guided_phase(session.practice,profile,"A0")
            provider=CourseProvider(Config(),create_provider,selected=args.provider,
                                    cloud_allowed=bool(os.environ.get("DEEPSEEK_API_KEY")))
            config=replace(Config(),tts_backend="supertonic",tts_voice="M1",tts_switch_pause=.05,stt_backend="whisper")
            port=DesktopPort(sys.stdin,emit,interrupt=interruption.request)
            port.start()
            name="desktop-beta-"+datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")+"-"+uuid.uuid4().hex[:8]+".jsonl"
            path=ROOT/"data"/name
            report=BetaReport(path,session.practice.course,"A0",phase,db=db)
            emit({"event":"report","path":str(path)})
            class LazyIO:
                def __init__(self):
                    self.inner=None
                def get(self):
                    if self.inner is None:
                        lesson.status("loading")
                        self.inner=VoiceBranchIO(config,read=self.read,write=self.write,
                          measure=self.measure,on_transcript=self.transcript,confirm_always=args.confirm,
                          beta_silence_ms=args.silence_ms,auto_retry_uncertain=True,
                          manual_port=None if args.auto_send else port)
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
                    return text if action=="confirm" else "/discard"
                def write(self,text):
                    if text.startswith("Фонемная подсказка"):
                        emit({"event":"phoneme","text":text})
                    elif text.startswith("Неуверенное распознавание"):
                        emit({"event":"notice","text":text})
                def transcript(self,text,automatic):
                    self.last_text=text
                    emit({"event":"transcript","text":text,"automatic":automatic})
                def speak(self,text):
                    self.get().speak(text)
                @property
                def capture_status(self):
                    return self.inner.capture_status if self.inner else "idle"
                def set_guided_capture(self,short,*,active=True):
                    inner=self.get()
                    inner.guided_short=short
                    inner.guided_active=active
                def capture(self):
                    return self.get().capture()
                def close(self):
                    if self.inner:
                        self.inner.close()
            io=LazyIO()
            lesson=DesktopLesson(session,provider,io,port,profile=profile,level="A0",phase=phase,report=report,play=play_wav,hands_free=True)
            try:
                lesson.run()
            finally:
                report.close()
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
