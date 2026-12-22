"""Standalone LAN listen-and-repeat practice: local playback, no input audio."""
import argparse
from contextlib import redirect_stdout
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from course.desktop_protocol import DesktopPort,ProtocolWriter,SessionControl
from course.ui_pronunciation import BY_ID,SCHEMA,apply,examples
from course.ui_catalog import DB_NAME,open_session
from course.ui_profiles import active_profile
from course.session_lock import session_lock
from course.synthesized_audio import wave_duration
from course_remote_audio import RemoteAudio


def practice(port,unit,render,play):
    """Complete only after successful playback and explicit acknowledgement.
    Pause repeats the current example. No capture, transcript or grader.
    """
    def emit(event,**fields):
        port.emit({"event":event,**fields})
    emit("lesson",title=unit["title"],lines=[unit["tip"],
         "Послушай и повтори вслух. Микрофон не нужен; произношение не оценивается."])
    texts=examples(unit)
    def progress(done):
        emit("guided_progress",lesson_completed=done,lesson_total=len(texts),lesson_title=unit["title"])
    progress(0)
    while True:
        try:
            emit("phase",phase="thinking")
            choice,_=port.ask("pronunciation_intro",("continue","stop"))
            if choice!="continue":return False
            break
        except SessionControl as exc:
            if exc.reason!="paused":raise
            port.wait_resume()
    for index,example in enumerate(texts):
        raw=None
        while True:
            try:
                port.checkpoint()
                emit("task",id="pronunciation."+str(index),prompt="Послушай и повтори вслух.",
                     stimulus=example,options=[],oral=False,has_audio=True)
                emit("phase",phase="speaking")
                try:
                    if raw is None:
                        raw=render(example)
                        wave_duration(raw)
                    port.checkpoint()
                    play(raw)
                except Exception:
                    raw=None
                    emit("notice",text="Не удалось воспроизвести образец. Попробуй ещё раз.")
                    emit("phase",phase="thinking")
                    choice,_=port.ask("pronunciation_retry",("retry","stop"))
                    if choice!="retry":return False
                    continue
                emit("phase",phase="thinking")
                choice,_=port.ask("pronunciation_repeat",("continue","replay","stop"))
                if choice=="replay":continue
                if choice!="continue":return False
                progress(index+1)
                break
            except SessionControl as exc:
                if exc.reason!="paused":raise
                port.wait_resume()
    return True


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--voice-root",type=Path,required=True)
    parser.add_argument("--remote-spool",type=Path,required=True)
    parser.add_argument("--profile-id",required=True)
    parser.add_argument("--level",required=True)
    parser.add_argument("--unit",choices=tuple(BY_ID),required=True)
    parser.add_argument("--tts-socket")
    parser.add_argument("--tts-lease")
    args=parser.parse_args()
    writer=ProtocolWriter(sys.stdout)
    port=DesktopPort(sys.stdin,writer)
    writer.bind_disconnect(lambda:port.receive({"action":"finish"}))
    port.start()
    reason="pronunciation_pending"
    code=0
    with redirect_stdout(sys.stderr):
        try:
            os.environ["HF_HUB_OFFLINE"]="1"
            os.environ["TRANSFORMERS_OFFLINE"]="1"
            db=ROOT/"data"/DB_NAME
            with session_lock(db):
                session=open_session(db,ROOT/"course")
                profile=active_profile(session,args.profile_id)
                session.require_mobile_a0_check_closed(profile)
                store=session.practice
                with store._connection() as con:
                    con.executescript(SCHEMA)
                with store._transaction() as con:
                    row=con.execute("SELECT study_level FROM ui_profiles WHERE id=?",(profile,)).fetchone()
                    if not row or row[0]!=args.level:raise ValueError("Уровень изменился. Обнови экран.")
                    result=apply(con,profile,"start",level=args.level,unit_id=args.unit)
                    token=result["pending"]["token"]
                if bool(args.tts_socket)!=bool(args.tts_lease):
                    raise ValueError("Invalid playback lease")
                if args.tts_socket:
                    from course_tts_service import ResidentClient
                    render=ResidentClient(args.tts_socket,args.tts_lease,check=port.checkpoint).practice
                else:
                    from course_voice_io import enable_voice_checkout,LocalPracticeRenderer
                    enable_voice_checkout(args.voice_root)
                    render=LocalPracticeRenderer()
                remote=RemoteAudio(port,args.remote_spool,60)
                if practice(port,BY_ID[args.unit],render,remote.play_wav):
                    port.checkpoint()
                    with store._transaction() as con:
                        apply(con,profile,"complete",level=args.level,token=token)
                    reason="pronunciation_complete"
        except SessionControl:
            pass
        except Exception:
            import traceback
            traceback.print_exc(file=sys.stderr)
            writer({"event":"error","text":"Тренировка недоступна. Проверь локальную озвучку на Mac."})
            code=1
        finally:
            writer({"event":"summary","reason":reason})
            writer({"event":"phase","phase":"finished"})
    return code

if __name__=="__main__":
    sys.exit(main())
