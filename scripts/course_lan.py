"""Authenticated HTTPS LAN client for the native course worker.

Only one active lesson process; same bridge and SQLite as Swift. No raw
audio exposed outside the authenticated connection. No internet binding
by default. Use a certificate trusted by the phone, with the LAN IP SAN.
"""
import argparse
from collections import deque
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import hmac
import json
import mimetypes
import os
from pathlib import Path
import re
import secrets
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit,parse_qs

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from course.ui_catalog import public_dashboard,change_profile,open_session,authored_levels,DB_NAME,completed_replay_lesson,completed_remediation_lesson
from course.ui_profiles import list_profiles
from course.provider_selection import read_deepseek_key
from course.a0_diagnostic_runner import task_requires_model
WEB_DIST=ROOT/"web-svelte"/"dist"
MAX_PCM=60*32000
START_FIELDS=frozenset({"share_transcript","manual_send","confirm","silence_ms","show_text","tts_voice","speech_speed","switch_pause","mode","profile_id","level","replay_phase","replay_lesson","pronunciation_unit","diagnostic_modality","diagnostic_resume_token","diagnostic_ready_token"})


def strict_json(raw):
    def unique(pairs):
        value={}
        for key,item in pairs:
            if key in value:
                raise ValueError("Duplicate JSON field")
            value[key]=item
        return value
    def invalid_constant(_):
        raise ValueError("Invalid JSON constant")
    return json.loads(raw,object_pairs_hook=unique,parse_constant=invalid_constant)

def reviewed_a0_audio():
    """Only a reviewed, course-pinned index can enable diagnostic audio.

    Invalid/missing audio must not block written checks or publish a script.
    Do not silently fall back to an older index when the preferred one exists.
    """
    from course.reviewed_audio import ReviewedAudio
    override=os.environ.get("AI_TUTOR_A0_AUDIO_ROOT")
    if override is not None:
        if not override.strip():
            return None,None
        roots=((ROOT/Path(override).expanduser()).resolve(),)
    else:
        roots=(ROOT/"data/course-audio-a0",ROOT/"data/course-beta-audio45")
    for assets in roots:
        index=assets/"reviewed.json"
        if index.is_file():
            try:
                return assets,ReviewedAudio(ROOT/"course",assets,json.loads(index.read_bytes()))
            except (ValueError,OSError,KeyError,TypeError):
                return None,None
    return None,None


class Worker:
    def __init__(self,voice_root,tts_host=None,*,provider=None):
        self.provider=provider or os.environ.get("AI_TUTOR_LLM_PROVIDER","deepseek")
        if self.provider not in ("deepseek","local"):
            raise ValueError("AI_TUTOR_LLM_PROVIDER: deepseek или local")
        self.voice_root=Path(voice_root)
        self.tts_host=tts_host
        self.condition=threading.Condition()
        self.events=deque(maxlen=256)
        self.seq=0
        self.process=None
        self.request=None
        self.spool=None
        self.last_seen=time.monotonic()
        self.generation=0
        self.running=False
        self.shutting_down=False

    def emit(self,event):
        with self.condition:
            self.seq+=1
            self.events.append((self.seq,event))
            if event.get("event")=="request":self.request=event
            elif event.get("event") in ("request_expired","phase") and (event.get("event")=="request_expired" or event.get("phase") in ("paused","finished")):
                self.request=None
            self.condition.notify_all()

    def start(self,opts):
        if not isinstance(opts,dict) or set(opts)-START_FIELDS:raise ValueError("Invalid settings")
        # share_transcript is an ignored legacy field for older installed clients.
        if any(type(opts[key]) is not bool for key in ("share_transcript","manual_send","confirm","show_text") if key in opts):
            raise ValueError("Invalid boolean setting")
        provider=self.provider
        mode=opts.get("mode","lesson")
        if mode not in ("lesson","talk","replay","remediation","diagnostic","pronunciation"):
            raise ValueError("Invalid lesson settings")
        silence=opts.get("silence_ms",2500)
        if type(silence) is not int or silence not in (1500,2500,4000):raise ValueError("Invalid silence")
        voice=opts.get("tts_voice","M1");speed=opts.get("speech_speed",.95);pause=opts.get("switch_pause",50)
        profile=opts.get("profile_id")
        if not isinstance(voice,str) or not re.fullmatch(r"[MF][1-5]",voice) or type(speed) not in (int,float) or not .8<=speed<=1.3 or type(pause) is not int or pause not in (0,50,100):raise ValueError("Invalid voice settings")
        if not isinstance(profile,str) or not 1<=len(profile)<=128:raise ValueError("Выбери профиль.")
        with self.condition:
            if self.shutting_down:raise ValueError("Сервер завершает работу.")
            if self.running:raise ValueError("Занятие уже идёт.")
            diagnostic_assets,diagnostic_audio=reviewed_a0_audio() if mode=="diagnostic" else (None,None)
            session=open_session(ROOT/"data"/DB_NAME,ROOT/"course",audio=diagnostic_audio)
            current,profiles=list_profiles(session)
            if current!=profile:raise ValueError("Профиль изменился. Обнови экран.")
            level=next(p["study_level"] for p in profiles if p["id"]==current)
            if opts.get("level",level)!=level:raise ValueError("Уровень изменился. Обнови экран.")
            authored_levels(session.practice.course,level)
            if mode=="diagnostic":
                from course.a0_assessment import MOBILE_MODALITIES
                if level!="A0":
                    raise ValueError("Независимая проверка доступна только на A0.")
                expected=opts.get("diagnostic_modality")
                if "diagnostic_modality" in opts and (not isinstance(expected,str) or expected not in MOBILE_MODALITIES):
                    raise ValueError("Тип проверки изменился. Обнови прогресс.")
                mobile=session.validate_mobile_a0_start(profile,expected_modality=expected,
                                                        resume_token=opts.get("diagnostic_resume_token"),
                                                        ready_token=opts.get("diagnostic_ready_token"),
                                                        require_ready_token=True)
                modality=mobile["modality"]
                diagnostic_task=session.mobile_a0_task_id(profile,mobile)
            elif any(k in opts for k in ("diagnostic_modality","diagnostic_resume_token","diagnostic_ready_token")):
                raise ValueError("Invalid diagnostic selection")
            else:
                # Fast admission check; the child revalidates under the
                # cross-process session lock before presenting any content.
                session.require_mobile_a0_check_closed(profile)
            if mode=="replay":
                completed_replay_lesson(session,level,opts.get("replay_phase"),opts.get("replay_lesson"))
            elif mode=="remediation":
                completed_remediation_lesson(session,profile,level,opts.get("replay_phase"),opts.get("replay_lesson"))
            elif "replay_phase" in opts or "replay_lesson" in opts:
                raise ValueError("Invalid replay selection")
            if mode=="pronunciation":
                from course.ui_pronunciation import BY_ID
                unit=opts.get("pronunciation_unit")
                if not isinstance(unit,str) or unit not in BY_ID:raise ValueError("Неизвестная тренировка.")
            elif "pronunciation_unit" in opts:
                raise ValueError("Invalid pronunciation selection")
            needs_model=mode!="pronunciation" and (mode!="diagnostic" or task_requires_model(diagnostic_task))
            if needs_model and provider=="deepseek" and not read_deepseek_key(ROOT/".env"):
                raise ValueError("DeepSeek нужен ключ DEEPSEEK_API_KEY в локальном .env или окружении.")
            self.spool=tempfile.TemporaryDirectory(prefix="ai-tutor-lan-")
            args=[str(self.voice_root/".venv/bin/python"),"-u",str(ROOT/"scripts/course_desktop_bridge.py"),
                  "--voice-root",str(self.voice_root),"--remote-spool",self.spool.name,
                  "--provider",provider,"--silence-ms",str(silence),"--profile-id",profile,"--level",level,
                  "--tts-voice",voice,"--speech-speed",str(speed),"--switch-pause",str(pause)]
            if opts.get("confirm") is True:args.append("--confirm")
            if opts.get("manual_send") is False:args.append("--auto-send")
            if mode=="talk":args.append("--free-talk")
            if mode=="diagnostic":
                args.extend(["--diagnostic","--diagnostic-modality",modality,"--diagnostic-task-id",diagnostic_task])
                if mobile["status"]=="resume":
                    args.extend(["--diagnostic-resume-token",opts["diagnostic_resume_token"]])
            if mode in ("replay","remediation"):
                args.extend(["--replay-phase",opts["replay_phase"],"--replay-lesson",opts["replay_lesson"]])
                if mode=="remediation":args.append("--remediation")
            # For A0 ordinary lessons and diagnostics use the same validated
            # reviewed index. An obsolete/invalid index must not block written
            # lessons, or silently fall back to another index.
            if mode=="diagnostic":
                audio_roots=(diagnostic_assets,) if diagnostic_assets is not None else ()
            elif mode in ("talk","pronunciation"):
                audio_roots=()
            elif level=="A0":
                practice_assets,_=reviewed_a0_audio()
                audio_roots=(practice_assets,) if practice_assets is not None else ()
            else:
                audio_roots=(ROOT/"data/course-beta-audio45",)
            for assets in audio_roots:
                if (assets/"reviewed.json").is_file():
                    args.extend(["--asset-root",str(assets),"--reviewed-index",str(assets/"reviewed.json")])
                    break
            if mode=="pronunciation":
                args=[str(self.voice_root/".venv/bin/python"),"-u",str(ROOT/"scripts/course_pronunciation_bridge.py"),
                      "--voice-root",str(self.voice_root),"--remote-spool",self.spool.name,
                      "--profile-id",profile,"--level",level,"--unit",unit]
            self.events.clear();self.seq=0;self.request=None;self.generation+=1
            lease=None
            try:
                if self.tts_host is not None:
                    path,lease=self.tts_host.activate()
                    args.extend(["--tts-socket",str(path),"--tts-lease",lease])
                self.process=subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                    stderr=None,cwd=ROOT,text=True,encoding="utf-8",bufsize=1,start_new_session=True)
            except Exception:
                if self.tts_host is not None:self.tts_host.revoke(lease)
                self.spool.cleanup();self.spool=None
                raise
            self.running=True
            self.last_seen=time.monotonic()
            generation=self.generation
            threading.Thread(target=self._read,args=(self.process,self.spool,lease),daemon=True).start()
            threading.Thread(target=self._watch,args=(self.process,generation),daemon=True).start()
            return generation

    def _read(self,process,spool,lease=None):
        try:
            for line in process.stdout:
                if len(line)>200000:continue
                try:event=json.loads(line)
                except ValueError:continue
                if isinstance(event,dict):
                    # Local report paths and internal readiness need not be
                    # exposed to the phone.
                    if event.get("event")=="report":continue
                    self.emit(event)
        finally:
            code=process.wait()
            if self.tts_host is not None:self.tts_host.revoke(lease)
            with self.condition:
                self.request=None;self.running=False
                self.events.append((self.seq+1,{"event":"worker_end","code":code}))
                self.seq+=1
                spool.cleanup();self.spool=None
                self.condition.notify_all()

    def _watch(self,process,generation):
        while process.poll() is None:
            time.sleep(2)
            with self.condition:
                if generation!=self.generation or not self.running:return
                if time.monotonic()-self.last_seen>60:
                    try:self._send({"action":"finish"})
                    except (OSError,ValueError):pass
                    break
        if process.poll() is None:
            try:process.wait(timeout=15)
            except subprocess.TimeoutExpired:process.terminate()

    def _send(self,msg):
        if not self.running or self.process is None:raise ValueError("Нет активного занятия.")
        self.process.stdin.write(json.dumps(msg,ensure_ascii=False)+"\n")
        self.process.stdin.flush()

    def _require_generation(self,generation):
        # Caller holds condition. A request id is only unique within one
        # worker process; never allow a previous browser session to reuse it.
        if type(generation) is not int or generation!=self.generation or not self.running:
            raise ValueError("Занятие уже неактуально.")

    def command(self,msg):
        if not isinstance(msg,dict) or set(msg)-{"action","id","text","generation"}:raise ValueError("Invalid command")
        action=msg.get("action")
        if not isinstance(action,str):raise ValueError("Invalid command action")
        with self.condition:
            self._require_generation(msg.get("generation"))
            if action in ("pause","resume","finish"):
                if set(msg)!={"action","generation"}:raise ValueError("Invalid control command")
                self.request=None
                self._send({"action":action})
                self.last_seen=time.monotonic()
                return
            request=self.request
            if (not request or type(msg.get("id")) is not int or msg["id"]!=request.get("id")
                    or action not in request.get("actions",[]) or action=="upload"):
                raise ValueError("Запрос уже неактуален.")
            value=msg.get("text","")
            if not isinstance(value,str) or len(value)>20000:raise ValueError("Invalid text")
            if action=="accept_transcript" and value:
                raise ValueError("Нельзя редактировать расшифровку независимого устного ответа.")
            if action in ("answer_text","question_text") and (not value.strip() or len(value)>1000):
                raise ValueError("Напиши сообщение длиной до 1000 символов.")
            self._send({"action":action,"id":msg["id"],"text":value})
            self.request=None
            self.last_seen=time.monotonic()

    def upload(self,token,raw,*,generation=None):
        with self.condition:
            self._require_generation(generation)
            request=self.request
            if not request or request.get("kind")!="remote_capture" or request["id"]!=token:
                raise ValueError("Запись больше не ожидается.")
            if not 0<len(raw)<=min(MAX_PCM,request["max_seconds"]*32000) or len(raw)%2:
                raise ValueError("Invalid PCM size")
            name=secrets.token_hex(16)+".pcm"
            path=Path(self.spool.name)/name
            with path.open("xb") as f:f.write(raw)
            try:self._send({"action":"upload","id":token,"text":name})
            except Exception:
                path.unlink(missing_ok=True)
                raise
            self.request=None
            self.last_seen=time.monotonic()

    def audio(self,name,*,generation=None):
        with self.condition:
            self._require_generation(generation)
            request=self.request
            if not request or request.get("kind")!="remote_playback" or request.get("audio")!=name:
                raise ValueError("Аудио недоступно.")
            if not re.fullmatch(r"[a-f0-9]{32}\.wav",name):raise ValueError("Invalid audio")
            path=Path(self.spool.name)/name
            if path.is_symlink():raise ValueError("Invalid audio")
            return path.read_bytes()

    def status(self):
        # Recovery screen: do not renew the old worker's inactivity lease,
        # replay expired requests, or disclose its transcript.
        with self.condition:
            return {"running":self.running,"generation":self.generation,"seq":self.seq}

    def poll(self,generation,after):
        with self.condition:
            if generation!=self.generation:return {"reset":True,"generation":self.generation,"events":[],"running":self.running}
            self.last_seen=time.monotonic()
            self.condition.wait_for(lambda:generation!=self.generation or self.seq>after or not self.running,timeout=20)
            if generation!=self.generation:return {"reset":True,"generation":self.generation,"events":[],"running":self.running}
            self.last_seen=time.monotonic()
            if self.events and after<self.events[0][0]-1:
                return {"reset":True,"generation":self.generation,"events":[],"running":self.running}
            return {"generation":self.generation,"events":[{"seq":i,**e} for i,e in self.events if i>after],
                    "running":self.running}

    def stop(self):
        # The worker is in a separate process group: terminal Ctrl+C reaches
        # only the LAN server. Request finish even while the lesson is paused,
        # close stdin as a fallback and allow the worker to flush its report.
        with self.condition:
            self.shutting_down=True
            process=self.process if self.running else None
            if process is not None:
                try:self._send({"action":"finish"})
                except (OSError,ValueError):pass
                try:process.stdin.close()
                except (OSError,ValueError):pass
        if process is not None:
            try:process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            with self.condition:
                self.condition.wait_for(lambda:not self.running,timeout=5)

class Server(ThreadingHTTPServer):
    daemon_threads=True
    allow_reuse_address=True
    def __init__(self,address,worker,token,context=None,pairing_code=None):
        self.worker=worker;self.token=token;self.context=context
        self.pairing_code=pairing_code
        self.pairing_lock=threading.Lock()
        self.pairing_failures=0
        self.pairing_locked_until=0
        self.last_tls_warning=0
        super().__init__(address,Handler)

    def pair(self,code):
        # Global limit rather than per-IP: changing client addresses cannot
        # bypass the guessing limit. The short code never becomes an API key.
        with self.pairing_lock:
            now=time.monotonic()
            if now<self.pairing_locked_until:
                return 429,{"error":"Слишком много попыток. Попробуй через минуту."}
            if (self.pairing_code is not None and isinstance(code,str)
                    and re.fullmatch(r"[0-9]{6}",code)
                    and hmac.compare_digest(code,self.pairing_code)):
                self.pairing_failures=0
                return 200,{"token":self.token}
            self.pairing_failures+=1
            if self.pairing_failures>=5:
                self.pairing_locked_until=now+60
                self.pairing_failures=0
                return 429,{"error":"Слишком много попыток. Попробуй через минуту."}
            return 401,{"error":"Неверный код подключения."}

    def handle_error(self,request,client_address):
        exc=sys.exc_info()[1]
        if isinstance(exc,ssl.SSLError) and exc.reason in (
                "SSLV3_ALERT_CERTIFICATE_UNKNOWN","TLSV1_ALERT_UNKNOWN_CA","SSLV3_ALERT_BAD_CERTIFICATE"):
            now=time.monotonic()
            with self.pairing_lock:
                if not self.last_tls_warning or now-self.last_tls_warning>=10:
                    self.last_tls_warning=now
                    print("HTTPS: клиент отклонил сертификат. Установи текущий tutor-ca.cer как доверенный CA и открой адрес в Chrome/Safari.",file=sys.stderr,flush=True)
            return
        super().handle_error(request,client_address)
    def get_request(self):
        sock,addr=super().get_request()
        if self.context is None:return sock,addr
        try:return self.context.wrap_socket(sock,server_side=True,do_handshake_on_connect=False),addr
        except Exception:sock.close();raise

class Handler(BaseHTTPRequestHandler):
    protocol_version="HTTP/1.1"
    def log_message(self,*args):pass
    def setup(self):
        super().setup()
        self.connection.settimeout(35)
        if self.server.context is not None:self.connection.do_handshake()

    def reply(self,status,data,ctype="application/json; charset=utf-8"):
        if not isinstance(data,bytes):data=json.dumps(data,ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type",ctype)
        self.send_header("Content-Length",str(len(data)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("X-Frame-Options","DENY")
        self.send_header("Content-Security-Policy","default-src 'self'; connect-src 'self'; script-src 'self'; style-src 'self'; media-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers();self.wfile.write(data)

    def authorized(self):
        value=self.headers.get("Authorization","")
        return value.isascii() and hmac.compare_digest(value,"Bearer "+self.server.token)

    def body(self,limit):
        if self.headers.get("Transfer-Encoding"):raise ValueError("Unsupported transfer encoding")
        n=int(self.headers.get("Content-Length","0"))
        if not 0<=n<=limit:raise ValueError("Request too large")
        raw=self.rfile.read(n)
        if len(raw)!=n:raise ValueError("Incomplete request")
        return raw

    def dispatch(self,method):
        try:
            u=urlsplit(self.path);path=u.path;params=parse_qs(u.query)
            # Единственный клиент — собранный Svelte; корень ведёт в UI.
            if method=="GET" and path in ("/","/index.html","/ui"):
                self.send_response(302)
                self.send_header("Location","/ui/")
                self.send_header("Content-Length","0")
                self.send_header("Cache-Control","no-store")
                self.end_headers()
                return
            if method=="GET" and (path in ("/ui/","/ui/index.html","/ui/pcm-worklet.js","/ui/manifest.webmanifest","/ui/service-worker.js","/ui/icon-192.png","/ui/icon-512.png","/ui/icon-180.png") or re.fullmatch(r"/ui/assets/[A-Za-z0-9_-]+\.(?:js|css)",path)):
                file=WEB_DIST/("index.html" if path in ("/ui/","/ui/index.html") else path.removeprefix("/ui/"))
                if not file.is_file():
                    return self.reply(404,{"error":"Интерфейс не собран. Выполни bash scripts/setup.sh и bash scripts/course_lan.sh."})
                return self.reply(200,file.read_bytes(),"application/manifest+json" if path.endswith(".webmanifest") else "application/javascript" if path.endswith(".js") else mimetypes.guess_type(file)[0] or "application/octet-stream")
            if method=="GET" and path in ("/app.js","/style.css","/pcm-worklet.js","/hold-mic.js","/lesson-ui.js"):
                return self.reply(404,{"error":"Старый интерфейс удалён. Открой /ui/."})
            if method=="POST" and path=="/api/pair":
                msg=strict_json(self.body(1024))
                if not isinstance(msg,dict) or set(msg)!={"code"}:raise ValueError("Invalid pairing request")
                status,result=self.server.pair(msg["code"])
                return self.reply(status,result)
            if not self.authorized():
                # Do not keep a connection alive with unread unauthorized body.
                self.close_connection=True
                return self.reply(401,{"error":"Нужен код подключения."})
            w=self.server.worker
            if method=="GET":
                if path=="/api/placement":
                    from course.ui_placement import public_questions
                    return self.reply(200,{"questions":public_questions()})
                if path=="/api/dashboard":
                    db=ROOT/"data"/DB_NAME
                    db.parent.mkdir(parents=True,exist_ok=True)
                    return self.reply(200,public_dashboard(db,ROOT/"course",audio=reviewed_a0_audio()[1]))
                if path=="/api/session":
                    return self.reply(200,w.status())
                if path=="/api/events":
                    return self.reply(200,w.poll(int(params["generation"][0]),int(params["after"][0])))
                if path.startswith("/api/audio/"):
                    return self.reply(200,w.audio(path.rsplit("/",1)[1],generation=int(params["generation"][0])),"audio/wav")
            if method=="POST":
                if path=="/api/placement":
                    from course.ui_placement import recommend
                    msg=strict_json(self.body(4096))
                    if not isinstance(msg,dict) or set(msg)!={"answers"}:raise ValueError("Некорректная проверка уровня.")
                    return self.reply(200,recommend(msg["answers"]))
                if path=="/api/voice":
                    w.upload(int(params["id"][0]),self.body(MAX_PCM),generation=int(params["generation"][0]));return self.reply(200,{"ok":True})
                if path=="/api/pronunciation":
                    msg=strict_json(self.body(4096))
                    if not isinstance(msg,dict) or set(msg)!={"profile_id"}:
                        raise ValueError("Invalid pronunciation catalog request")
                    from course.ui_pronunciation import action
                    with w.condition:
                        if w.running:raise ValueError("Сначала заверши текущее занятие.")
                        result=action(ROOT/"data"/DB_NAME,ROOT/"course","catalog",expected=msg["profile_id"])
                    return self.reply(200,result)
                if path=="/api/vocabulary/context":
                    msg=strict_json(self.body(65536))
                    if not isinstance(msg,dict) or set(msg)-{"action","profile_id","card_id","answer"}:raise ValueError("Invalid contextual recall request")
                    from course.ui_contextual_recall import action
                    db=ROOT/"data"/DB_NAME
                    with w.condition:
                        if w.running:
                            raise ValueError("Сначала заверши текущее занятие.")
                        result=action(db,ROOT/"course",msg.get("action"),expected=msg.get("profile_id"),token=msg.get("card_id"),answer=msg.get("answer"))
                    return self.reply(200,result)
                if path=="/api/vocabulary":
                    msg=strict_json(self.body(65536))
                    if not isinstance(msg,dict) or set(msg)-{"action","profile_id","card_id","rating"}:raise ValueError("Invalid vocabulary request")
                    from course.ui_vocabulary import action
                    db=ROOT/"data"/DB_NAME
                    # Like contextual recall, serialize with start(), including
                    # the interval before the child acquires the session lock.
                    with w.condition:
                        if w.running:raise ValueError("Сначала заверши текущее занятие.")
                        result=action(db,ROOT/"course",msg.get("action"),expected=msg.get("profile_id"),
                                      token=msg.get("card_id"),rating=msg.get("rating"))
                    return self.reply(200,result)
                if path=="/api/a0/skip-pending":
                    msg=strict_json(self.body(4096))
                    if not isinstance(msg,dict) or set(msg)!={"profile_id","token"}:
                        raise ValueError("Invalid A0 skip request")
                    from course.ui_catalog import skip_pending_a0_check
                    with w.condition:
                        if w.running:raise ValueError("Сначала заверши текущее занятие.")
                        result=skip_pending_a0_check(ROOT/"data"/DB_NAME,ROOT/"course",
                                                     expected=msg["profile_id"],token=msg["token"])
                    return self.reply(200,result)
                if path=="/api/profile":
                    msg=strict_json(self.body(65536))
                    if not isinstance(msg,dict) or set(msg)-{"action","profile_id","name","level","fact_id","text","share_cloud"}:raise ValueError("Invalid profile request")
                    if msg.get("action") in ("memory_add","memory_edit","memory_share"):
                        raise ValueError("Память изменяется в разговоре с репетитором.")
                    if msg.get("action")=="address_name" and msg.get("name")!="":
                        raise ValueError("Имя для обращения можно сообщить репетитору в разговоре.")
                    db=ROOT/"data"/DB_NAME
                    # Serialize profile mutations with start(), including the
                    # interval before the child acquires its SQLite lock.
                    with w.condition:
                        if w.running:
                            raise ValueError("Сначала заверши текущее занятие.")
                        result=change_profile(db,ROOT/"course",msg.get("action"),profile_id=msg.get("profile_id"),name=msg.get("name"),level=msg.get("level"),
                                              fact_id=msg.get("fact_id"),text=msg.get("text"),share_cloud=msg.get("share_cloud"),audio=reviewed_a0_audio()[1])
                    return self.reply(200,result)
                if path in ("/api/start","/api/command"):
                    msg=strict_json(self.body(65536))
                    if path=="/api/start":return self.reply(200,{"generation":w.start(msg)})
                    w.command(msg);return self.reply(200,{"ok":True})
            self.reply(404,{"error":"Не найдено."})
        except (ValueError,KeyError,TypeError,OverflowError,RuntimeError) as exc:
            self.close_connection=True
            self.reply(400,{"error":str(exc)[:200]})
        except (BrokenPipeError,ConnectionResetError,TimeoutError):pass
        except Exception:
            self.close_connection=True
            self.reply(500,{"error":"Ошибка локального сервера. Проверь терминал Mac."})
    def do_GET(self):self.dispatch("GET")
    def do_POST(self):self.dispatch("POST")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--voice-root",type=Path,default=ROOT,help="Корень установленного голосового runtime (по умолчанию этот проект)")
    p.add_argument("--host",default="127.0.0.1")
    p.add_argument("--port",type=int,default=8443)
    p.add_argument("--cert",type=Path,required=True)
    p.add_argument("--key",type=Path,required=True)
    p.add_argument("--provider",choices=("deepseek","local"),default=os.environ.get("AI_TUTOR_LLM_PROVIDER","deepseek"))
    a=p.parse_args()
    if not (a.voice_root/".venv/bin/python").is_file():p.error("Сначала выполни bash scripts/setup.sh")
    if not (WEB_DIST/"index.html").is_file():p.error("Svelte не собран; запусти bash scripts/course_lan.sh")
    if a.host in ("0.0.0.0","::"):p.error("Use a specific private LAN IP, not all interfaces")
    import ipaddress
    try:ip=ipaddress.ip_address(a.host)
    except ValueError:p.error("Use an explicit IP address")
    if ip.version!=4 or not (ip.is_private or ip.is_loopback) or ip.is_unspecified:p.error("Private IPv4 LAN IP required")
    context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version=ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(a.cert,a.key)
    token=secrets.token_urlsafe(32)
    # Default for this pilot's real LAN SuperTonic only. The original
    # per-session route remains an explicit diagnostic fallback.
    tts_host=None
    if os.environ.get("AI_TUTOR_TTS_BACKEND","supertonic")=="supertonic" and os.environ.get("AI_TUTOR_TTS_RESIDENT","1")=="1":
        from course_tts_service import TTSHost
        tts_host=TTSHost(a.voice_root.resolve())
    worker=Worker(a.voice_root.resolve(),tts_host,provider=a.provider)
    code=f"{secrets.randbelow(1000000):06d}"
    server=Server((a.host,a.port),worker,token,context=context,pairing_code=code)
    print(f"AI Tutor: https://{a.host}:{a.port}/")
    print(f"Код подключения: {code} (не передавай другим)",flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:
        try:worker.stop()
        finally:
            if tts_host is not None:tts_host.close()
            server.server_close()
if __name__=="__main__":main()
