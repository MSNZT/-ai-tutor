"""Private LAN-resident SuperTonic. No cloud, DB, microphone or STT weights.

One engine-owning thread. Foreground audio has priority over bounded speculative
authored prompts. Each lesson receives a revocable lease; tutor speech (foreground and speculative) is cached in bounded RAM
and cleared between leases. Practice audio is never cached here.
"""
import argparse
from collections import OrderedDict, deque
from concurrent.futures import Future
from dataclasses import dataclass
import io
import json
import math
import os
from pathlib import Path
import re
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import wave

CACHE_BYTES=32*1024*1024
MAX_WAV=20*1024*1024
MAX_HEADER=16384
MAX_TEXT=1600
MAX_WARM=4
RENDER_TIMEOUT=120
LEASE=re.compile(r"[0-9a-f]{32}\Z")

class TTSError(RuntimeError):
    pass

class Cancelled(TTSError):
    pass

@dataclass(frozen=True)
class Speech:
    text:str
    voice:str="M1"
    speed:float=.95
    pause:int=50
    kind:str="tutor"

    @classmethod
    def parse(cls,value):
        if not isinstance(value,dict) or set(value)!={"text","voice","speed","pause","kind"}:
            raise ValueError("Invalid speech request")
        text,voice,speed,pause,kind=(value[k] for k in ("text","voice","speed","pause","kind"))
        if not isinstance(text,str) or not text.strip() or len(text)>MAX_TEXT or any(ord(c)<32 and c not in "\r\n\t" for c in text):
            raise ValueError("Invalid speech text")
        if not isinstance(voice,str) or not re.fullmatch(r"[MF][1-5]",voice):
            raise ValueError("Invalid voice")
        if type(speed) not in (int,float) or not math.isfinite(speed) or not .8<=speed<=1.3:
            raise ValueError("Invalid rate")
        if type(pause) is not int or pause not in (0,50,100) or kind not in ("tutor","practice"):
            raise ValueError("Invalid speech settings")
        if kind=="practice" and (voice!="M1" or speed!=.95 or pause!=50):
            raise ValueError("Practice settings are fixed")
        return cls(text,voice,float(speed),pause,kind)

    def wire(self):
        return {"text":self.text,"voice":self.voice,"speed":self.speed,"pause":self.pause,"kind":self.kind}

class ResidentRenderer:
    """Same synthesis/stress, segmentation, native speed and PCM as voice-first.

    Practice uses its existing separate *rendering contract*, not another
    SuperTonic instance. Import the model only on the first actual request.
    """
    def __init__(self):
        self.backend=None

    def __call__(self,speech,check):
        import numpy as np
        from ai_tutor.inference.supertonic_tts import SupertonicTTS
        from ai_tutor.audio.processing import SpeechBuffer,prepare_text,pcm16
        from ai_tutor.audio.speech_plan import speech_parts
        from ai_tutor.audio.tempo import speech_rate
        check()
        if self.backend is None:
            self.backend=SupertonicTTS(speech.voice)
        self.backend.set_voice(speech.voice)
        self.backend.set_speed(speech_rate(speech.speed))
        frames=[]
        rate=None
        count=0
        def push(samples,current,practice=False):
            nonlocal rate,count
            check()
            if type(current) is not int or not 8000<=current<=96000 or (rate is not None and current!=rate):
                raise TTSError("Invalid sample rate")
            samples=np.asarray(samples,dtype=np.float32).reshape(-1)
            if not np.all(np.isfinite(samples)):
                raise TTSError("Invalid audio")
            if practice and samples.size and np.max(np.abs(samples))>1:
                raise TTSError("Invalid practice signal")
            pcm=(np.rint(samples*32767).astype("<i2") if practice else pcm16(samples).astype("<i2",copy=False))
            rate=current
            count+=len(pcm)
            if count>(60 if practice else 180)*rate or count*2+44>MAX_WAV:
                raise TTSError("Speech exceeds limit")
            frames.append(pcm.tobytes())
        def stream(text,language,practice=False):
            check()
            emitted=False
            for samples,r in self.backend.stream(text,language=language):
                push(samples,r,practice)
                emitted=True
            if not emitted:
                raise TTSError("No synthesized frames")
        if speech.kind=="practice":
            stream(speech.text,"en",True)
        else:
            for index,part in enumerate(speech_parts(prepare_text(speech.text),"en",
                                                    switch_pause=speech.pause/1000,vocative_pause=.16)):
                check()
                if count:
                    push(np.zeros(round(rate*(part.pause_before if index else .22)),dtype=np.float32),rate)
                buffer=SpeechBuffer(first=35,subsequent=120,maximum=320)
                for chunk in buffer.feed(part.text)+buffer.flush():
                    if any(ch.isalnum() for ch in chunk):
                        stream(chunk,part.language)
            if count:
                push(np.zeros(round(rate*.12),dtype=np.float32),rate)
        check()
        if not count:
            raise TTSError("No synthesized audio")
        out=io.BytesIO()
        with wave.open(out,"wb") as w:
            w.setnchannels(1);w.setsampwidth(2);w.setframerate(rate)
            w.writeframes(b"".join(frames))
        return out.getvalue()

class Broker:
    def __init__(self,renderer,*,cache_bytes=CACHE_BYTES):
        self.renderer=renderer
        self.limit=cache_bytes
        self.cv=threading.Condition()
        self.lease=None
        self.epoch=0
        self.warm_epoch=0
        self.foreground=deque()
        self.warm_queue=deque()
        self.cache=OrderedDict()
        self.cache_bytes=0
        self.stopped=False
        self.thread=threading.Thread(target=self._run,daemon=True,name="course-tts-engine")
        self.thread.start()

    def _check_lease(self,lease):
        if self.stopped or not isinstance(lease,str) or lease!=self.lease:
            raise Cancelled("Inactive speech session")

    def _cancel_locked(self,*,clear_cache=False):
        self.epoch+=1
        self.warm_epoch+=1
        self.warm_queue.clear()
        while self.foreground:
            _,_,_,future=self.foreground.popleft()
            future.set_exception(Cancelled("Audio cancelled"))
        if clear_cache:
            self.cache.clear()
            self.cache_bytes=0
        self.cv.notify_all()

    def activate(self,lease):
        if not isinstance(lease,str) or not LEASE.fullmatch(lease):
            raise ValueError("Invalid speech session")
        with self.cv:
            if self.stopped:raise Cancelled("Service closed")
            self._cancel_locked(clear_cache=True)
            self.lease=lease

    def revoke(self,lease):
        with self.cv:
            # Late cleanup from the old lesson must not revoke the new one.
            if lease==self.lease:
                self._cancel_locked(clear_cache=True)
                self.lease=None

    def cancel(self,lease,warm_only=False):
        with self.cv:
            self._check_lease(lease)
            if warm_only:
                self.warm_epoch+=1
                self.warm_queue.clear()
                self.cv.notify_all()
            else:
                self._cancel_locked()

    def warm(self,lease,items):
        if len(items)>MAX_WARM or any(s.kind!="tutor" or len(s.text)>400 for s in items):
            raise ValueError("Only bounded authored tutoring prompts can be warmed")
        with self.cv:
            self._check_lease(lease)
            self.warm_epoch+=1
            self.warm_queue=deque(dict.fromkeys(s for s in items if s not in self.cache))
            self.cv.notify_all()

    def render(self,lease,speech):
        future=Future()
        with self.cv:
            self._check_lease(lease)
            if speech.kind=="tutor" and speech in self.cache:
                self.cache.move_to_end(speech)
                future.set_result((self.cache[speech],True))
                return future
            if len(self.foreground)>=2:
                raise TTSError("Speech queue busy")
            self.foreground.append((lease,self.epoch,speech,future))
            self.cv.notify_all()
        return future

    def _put_cache(self,speech,raw):
        if len(raw)>self.limit:return
        old=self.cache.pop(speech,None)
        if old is not None:self.cache_bytes-=len(old)
        self.cache[speech]=raw
        self.cache_bytes+=len(raw)
        while self.cache_bytes>self.limit:
            _,value=self.cache.popitem(last=False)
            self.cache_bytes-=len(value)

    def _run(self):
        while True:
            with self.cv:
                self.cv.wait_for(lambda:self.stopped or self.foreground or self.warm_queue)
                if self.stopped:return
                if self.foreground:
                    lease,epoch,speech,future=self.foreground.popleft()
                    warm_epoch=None
                    # An earlier foreground render may have filled the
                    # cache after this identical job was enqueued.
                    if lease==self.lease and epoch==self.epoch and speech.kind=="tutor" and speech in self.cache:
                        self.cache.move_to_end(speech)
                        future.set_result((self.cache[speech],True))
                        continue
                else:
                    lease,epoch,speech,future=self.lease,self.epoch,self.warm_queue.popleft(),None
                    warm_epoch=self.warm_epoch
                    if speech in self.cache:continue
            def check():
                with self.cv:
                    self._check_lease(lease)
                    if epoch!=self.epoch or (future is None and (warm_epoch!=self.warm_epoch or self.foreground)):
                        raise Cancelled("Audio superseded")
            try:
                check()
                raw=self.renderer(speech,check)
                if not isinstance(raw,bytes) or not 44<len(raw)<=MAX_WAV:
                    raise TTSError("Invalid audio output")
                try:
                    with wave.open(io.BytesIO(raw),"rb") as wav:
                        frames=wav.getnframes()
                        if (not 0<frames<=180*wav.getframerate()
                                or len(wav.readframes(frames))!=frames*wav.getnchannels()*wav.getsampwidth()):
                            raise TTSError("Invalid audio output")
                except (wave.Error,EOFError) as exc:
                    raise TTSError("Invalid audio output") from exc
                # Check and commit cache atomically, not across a lease change.
                with self.cv:
                    check()
                    if speech.kind=="tutor":self._put_cache(speech,raw)
                    if future is not None:future.set_result((raw,False))
            except Exception as exc:
                if future is not None:future.set_exception(exc)
                # Speculation is optional and cannot terminate a lesson.

    def close(self):
        with self.cv:
            self.stopped=True
            self._cancel_locked(clear_cache=True)
            self.lease=None
        self.thread.join(timeout=2)

def _line(sock,limit,check=lambda:None):
    # Socket timeouts are polling intervals; keep cancellation and a hard
    # deadline active even if a model hangs or a peer stops transmitting.
    deadline=time.monotonic()+RENDER_TIMEOUT
    data=bytearray()
    while len(data)<=limit:
        check()
        if time.monotonic()>=deadline:raise TTSError("Speech service timed out")
        try:b=sock.recv(1)
        except socket.timeout:continue
        if not b:raise TTSError("Speech service disconnected")
        if b==b"\n":return bytes(data)
        data+=b
    raise TTSError("Oversized speech header")

def _json_line(value):
    raw=json.dumps(value,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()+b"\n"
    if len(raw)>MAX_HEADER:raise ValueError("Speech request too large")
    return raw

def rpc(path,msg,*,check=lambda:None,timeout=RENDER_TIMEOUT):
    deadline=time.monotonic()+timeout
    def progress():
        check()
        if time.monotonic()>=deadline:raise TTSError("Speech service timed out")
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as sock:
        sock.settimeout(.2)
        progress()
        sock.connect(str(path))
        sock.sendall(_json_line(msg))
        header=json.loads(_line(sock,MAX_HEADER,progress))
        if not isinstance(header,dict) or header.get("ok") is not True:
            raise TTSError("Local speech service failed")
        size=header.get("bytes",0)
        if type(size) is not int or not 0<=size<=MAX_WAV:raise TTSError("Invalid service payload")
        data=bytearray()
        while len(data)<size:
            progress()
            try:part=sock.recv(min(65536,size-len(data)))
            except socket.timeout:continue
            if not part:raise TTSError("Incomplete speech audio")
            data.extend(part)
        return header,bytes(data)

class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        sock=self.request
        sock.settimeout(.2)
        try:
            msg=json.loads(_line(sock,MAX_HEADER))
            if not isinstance(msg,dict):raise ValueError("Invalid message")
            op,lease=msg.get("op"),msg.get("lease")
            broker=self.server.broker
            raw=b"";cached=False
            if op=="ping" and set(msg)=={"op"}:pass
            elif op=="activate" and set(msg)=={"op","lease"}:broker.activate(lease)
            elif op=="revoke" and set(msg)=={"op","lease"}:broker.revoke(lease)
            elif op in ("cancel","cancel_warm") and set(msg)=={"op","lease"}:broker.cancel(lease,op=="cancel_warm")
            elif op=="warm" and set(msg)=={"op","lease","items"} and isinstance(msg["items"],list):
                broker.warm(lease,[Speech.parse(s) for s in msg["items"]])
            elif op=="render" and set(msg)=={"op","lease","speech"}:
                raw,cached=broker.render(lease,Speech.parse(msg["speech"])).result(timeout=RENDER_TIMEOUT)
            else:raise ValueError("Unknown speech request")
            sock.settimeout(4)
            sock.sendall(_json_line({"ok":True,"bytes":len(raw),"cached":cached})+raw)
        except Exception:
            # Never include lesson text or a model traceback in socket errors.
            try:sock.sendall(b'{"ok":false}\n')
            except OSError:pass

class SpeechServer(socketserver.ThreadingUnixStreamServer):
    daemon_threads=True
    def __init__(self,path,broker):
        self.broker=broker
        super().__init__(str(path),Handler)

class ResidentClient:
    def __init__(self,path,lease,*,check=lambda:None):
        self.path,self.lease,self.check=path,lease,check
        self.last_cached=False
    def _send(self,op,**kwargs):
        return rpc(self.path,{"op":op,"lease":self.lease,**kwargs},check=self.check)
    def render(self,speech):
        try:
            header,raw=self._send("render",speech=speech.wire())
            self.last_cached=bool(header.get("cached"))
            if not raw:raise TTSError("Missing speech audio")
            return raw
        except BaseException:
            self.cancel()
            raise
    def practice(self,text):
        return self.render(Speech(text,kind="practice"))
    def warm(self,items):
        if not items:return
        try:rpc(self.path,{"op":"warm","lease":self.lease,"items":[s.wire() for s in items]},timeout=1,check=self.check)
        except (TTSError,OSError,ValueError):pass
    def _cancel(self,op):
        try:rpc(self.path,{"op":op,"lease":self.lease},timeout=1)
        except (TTSError,OSError,ValueError):pass
    def cancel_warm(self):self._cancel("cancel_warm")
    def cancel(self):self._cancel("cancel")

class TTSHost:
    """LAN parent owns one subprocess, a private socket, and all leases."""
    def __init__(self,voice_root):
        self.voice_root=Path(voice_root)
        self.temp=None
        self.process=None
        self.path=None
    def ensure(self):
        if self.process is not None and self.process.poll() is None:return
        self.close()
        self.temp=tempfile.TemporaryDirectory(prefix="tutor-tts-",dir="/tmp")
        self.path=Path(self.temp.name)/"tts.sock"
        # No cloud token or learner data passed to synthesis worker.
        env={k:v for k,v in os.environ.items() if k in ("HOME","PATH","USER","LANG","LC_ALL","TMPDIR","VIRTUAL_ENV","HF_HOME","HF_HUB_CACHE","XDG_CACHE_HOME","SUPERTONIC_HOME","PYTHONNOUSERSITE")}
        env.update(HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1")
        try:
            self.process=subprocess.Popen([str(self.voice_root/".venv/bin/python"),"-u",__file__,
                "--serve",str(self.path),"--voice-root",str(self.voice_root)],
                stdin=subprocess.PIPE,stdout=None,stderr=None,env=env,start_new_session=True)
            end=time.monotonic()+8
            while time.monotonic()<end:
                if self.process.poll() is not None:break
                try:
                    rpc(self.path,{"op":"ping"},timeout=.5)
                    return
                except (OSError,TTSError):time.sleep(.05)
            raise TTSError("Не удалось запустить локальную озвучку.")
        except BaseException:
            self.close()
            raise
    def activate(self):
        import secrets
        self.ensure()
        lease=secrets.token_hex(16)
        rpc(self.path,{"op":"activate","lease":lease},timeout=2)
        return self.path,lease
    def revoke(self,lease):
        if self.path is None or lease is None:return
        try:rpc(self.path,{"op":"revoke","lease":lease},timeout=2)
        except (OSError,TTSError,ValueError):pass
    def close(self):
        if self.process is not None:
            try:self.process.stdin.close()
            except OSError:pass
            try:self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.terminate()
                try:self.process.wait(timeout=3)
                except subprocess.TimeoutExpired:self.process.kill();self.process.wait()
        self.process=None
        if self.temp is not None:self.temp.cleanup()
        self.temp=None;self.path=None

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--serve",type=Path,required=True)
    parser.add_argument("--voice-root",type=Path,required=True)
    args=parser.parse_args()
    from course_voice_io import enable_voice_checkout
    enable_voice_checkout(args.voice_root)
    # A parent crash closes the pipe. This child holds no durable state.
    def guard():
        sys.stdin.buffer.read()
        os._exit(0)
    threading.Thread(target=guard,daemon=True).start()
    os.umask(0o077)
    broker=Broker(ResidentRenderer())
    with SpeechServer(args.serve,broker) as server:
        server.serve_forever()

if __name__=="__main__":main()
