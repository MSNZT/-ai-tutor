"""Binary local-network audio bridge for the same VoiceBranchIO/runtime.

The browser sends mono 16 kHz PCM16. TTS is still the Mac's SuperTonic;
only the audio player/capture boundary is replaced. No browser speech API.
"""
import io
from pathlib import Path
import re
import secrets
from time import perf_counter
import wave

NAME=re.compile(r"[a-f0-9]{32}\.(?:wav|pcm)\Z")

class RemoteAudio:
    def __init__(self,port,spool,limit,auto_send=False,silence_ms=2500):
        self.port=port
        self.spool=Path(spool).resolve(strict=True)
        self.limit=min(60,limit)
        self.auto_send=bool(auto_send)
        self.silence_ms=silence_ms

    def capture(self,*,allow_text=False,allow_question=False):
        actions=("upload","discard")+(("answer_text",) if allow_text else ())+(("question_text",) if allow_question else ())
        # max_seconds limits the actual PCM, not time spent thinking.
        # The LAN worker already expires inactive clients via its heartbeat;
        # connected learners must not lose a turn before pressing the mic.
        action,name=self.port.ask("remote_capture",actions,
            max_seconds=self.limit,auto_send=self.auto_send,silence_ms=self.silence_ms)
        if action in ("answer_text","question_text"):
            if action not in actions or not isinstance(name,str) or not name.strip() or len(name)>1000:
                return None
            return {"input_mode":"written" if action=="answer_text" else "question","text":name.strip(),"confirmed":True}
        if action!="upload":return None
        import numpy as np
        if not NAME.fullmatch(name) or not name.endswith(".pcm"):
            raise ValueError("Invalid remote capture name")
        path=self.spool/name
        if path.is_symlink():raise ValueError("Invalid remote capture path")
        try:
            raw=path.read_bytes()
            if not 0<len(raw)<=self.limit*32000 or len(raw)%2:
                raise ValueError("Invalid remote PCM length")
            return np.frombuffer(raw,dtype="<i2").astype(np.float32)/32768.0
        finally:path.unlink(missing_ok=True)

    def play_wav(self,raw):
        if not isinstance(raw,bytes):raise ValueError("Expected WAV bytes")
        with wave.open(io.BytesIO(raw),"rb") as w:
            duration=w.getnframes()/w.getframerate()
        if not 0<duration<=180 or len(raw)>20*1024*1024:
            raise ValueError("Remote playback exceeds bounds")
        name=secrets.token_hex(16)+".wav"
        path=self.spool/name
        with path.open("xb") as f:f.write(raw)
        try:
            action,_=self.port.ask("remote_playback",("played","playback_failed"),
                                   timeout=duration+35,audio=name,duration=duration)
            if action!="played":raise RuntimeError("Не удалось воспроизвести звук на телефоне.")
        finally:path.unlink(missing_ok=True)

    def player(self):
        return RemotePlayer(self)

class RemotePlayer:
    """Compatible with voice-first LocalVoiceIO.speak_many's player factory."""
    def __init__(self,remote):
        self.remote=remote
        self.rate=None
        self.frames=0
        self.first_write_at=None
        self.underflows=0
        self.worker=None
        self.parts=[]
    def push(self,audio,rate):
        from ai_tutor.audio.processing import pcm16
        self.remote.port.checkpoint()
        if self.rate is not None and self.rate!=rate:raise ValueError("Inconsistent sample rates")
        self.rate=rate
        pcm=pcm16(audio)
        self.frames+=len(pcm)
        if self.frames>180*rate:raise ValueError("Speech exceeds remote limit")
        self.parts.append(pcm.astype("<i2",copy=False).tobytes())
    def finish(self):
        if not self.frames:return
        out=io.BytesIO()
        with wave.open(out,"wb") as w:
            w.setnchannels(1);w.setsampwidth(2);w.setframerate(self.rate)
            w.writeframes(b"".join(self.parts))
        self.first_write_at=perf_counter()
        self.remote.play_wav(out.getvalue())
    def close(self):
        self.parts.clear()
