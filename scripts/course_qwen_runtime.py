"""Resident, offline Qwen STT subprocess, independent of the tutor/TTS venv.

Only mono 16 kHz audio, an opaque sequence number and optionally an explicitly
selected language profile cross the pipe. No answer key, hotwords, task, user
database or cloud credentials.
The worker uses the pinned configuration selected by the public STT benchmark.
"""
import base64
from dataclasses import dataclass
import importlib.metadata
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import time
import unicodedata
from contextlib import redirect_stdout

REPO = "mlx-community/Qwen3-ASR-1.7B-8bit"
REVISION = "a8379a2e2f9e313c9292cdf1af4055ab56d50d55"
VERSIONS = {"mlx": "0.32.5", "mlx-audio": "0.6.12"}
LOCAL_PYTHON = Path(__file__).resolve().parents[1] / ".venv-qwen/bin/python"
EXISTING_PYTHON = Path.home() / "ai-tutor-validation/stt-bench/envs/mlx-audio/bin/python"
DEFAULT_PYTHON = LOCAL_PYTHON if LOCAL_PYTHON.is_file() else EXISTING_PYTHON
RATE = 16000
MAX_SECONDS = 120
MAX_BYTES = RATE * MAX_SECONDS * 2
MAX_REQUEST = ((MAX_BYTES + 2) // 3) * 4 + 1024
MAX_REPLY = 65536
MAX_TEXT = 16000
# The paired RU/EN policy audit showed truncation with the old 128-token cap.
# This is a ceiling, not a required output length; neutral first in Auto, with bounded language-recovery policy.
MAX_GENERATION_TOKENS = 2048
LANGUAGE_MODES = ("auto","en","ru")
LANGUAGE_NAMES = {"en":"English","ru":"Russian"}
PROFILE_LABELS = {"english","russian","en","ru"}
MAX_CROSS_SCRIPT_SECONDS = 3.5

def writing_scripts(text):
    return {unicodedata.name(c,"").split(" ",1)[0] for c in unicodedata.normalize("NFC",text)
            if unicodedata.category(c).startswith("L")}

def outside_profile(reported):
    label=str(reported or "").strip().casefold()
    return bool(label and label not in PROFILE_LABELS)

def retry_profile(text,reported,duration):
    """Audio-derived policy only; never compare a hypothesis to an answer.
    Real bilingual questions stay bilingual. Do not retry an empty decode.
    A foreign language tag counts even for Latin/Cyrillic text.
    """
    if not text.strip():return None
    if not supported_course_script(text) or outside_profile(reported):return "auto"
    label=str(reported or "").strip().casefold()
    scripts=writing_scripts(text)
    if duration<=MAX_CROSS_SCRIPT_SECONDS:
        if label in ("en","english") and scripts=={"CYRILLIC"}:return "en"
        if label in ("ru","russian") and scripts=={"LATIN"}:return "ru"
    return None

def admissible_candidate(text,reported,mode):
    if (not isinstance(text,str) or not text.strip() or len(text)>MAX_TEXT
            or "\x00" in text or not supported_course_script(text) or outside_profile(reported)):
        return False
    if mode=="auto":return True
    scripts=writing_scripts(text)
    label=str(reported or "").strip().casefold()
    return (not label or label in (mode,LANGUAGE_NAMES[mode].casefold())) and scripts<={
        "LATIN" if mode=="en" else "CYRILLIC"}


class STTBackendError(RuntimeError):
    """Technical failure, never an incorrect learner answer."""

@dataclass
class Transcript:
    text: str
    language: str
    audio_duration: float
    processing_time: float
    auto_acceptable: bool = False
    diagnostics: dict | None = None

    @property
    def rtf(self):
        return self.processing_time / self.audio_duration if self.audio_duration else 0.

def supported_course_script(text):
    """Reject unsupported scripts, not accents, code-switching or punctuation.

    Latin/Cyrillic is a script boundary, not a language classifier. Never
    transliterate or invent the target if the neutral decode is unusable.
    """
    return "\ufffd" not in text and all(not unicodedata.category(c).startswith("L")
               or unicodedata.name(c, "").startswith(("LATIN ", "CYRILLIC "))
               for c in unicodedata.normalize("NFC", text))


def language_hint(text, reported=None, target=None):
    """Письменность и метаданные — подсказки маршрутизации, не confidence.

    target сохранён в сигнатуре для совместимости; не влияет на язык.
    Не объявляем явно посторонний языковой тег английским только потому,
    что ученик выполняет английское задание. Сам текст не изменяем.
    """
    letters = [c for c in unicodedata.normalize("NFC", text)
               if unicodedata.category(c).startswith("L")]
    cyr = any(unicodedata.name(c, "").startswith("CYRILLIC ") for c in letters)
    lat = any(unicodedata.name(c, "").startswith("LATIN ") for c in letters)
    if cyr and lat:
        return "mixed", "script"
    label = str(reported or "").strip().casefold()
    known = {"english":"en", "russian":"ru", "en":"en", "ru":"ru"}
    if label and label not in known:
        return "und", "outside_profile"
    if cyr:
        return "ru", "script"
    if label:
        return known[label], "model"
    if lat:
        # Единственный язык на латинице в активном профиле RU/EN.
        # Это лишь предварительная гипотеза, не доказательство языка.
        return "en", "script_profile_hint"
    return "und", "unknown"

class QwenSTT:
    def __init__(self, *, python=None, worker=None, check=lambda:None,
                 startup_timeout=45., timeout=25.):
        self.python = Path(python or os.environ.get("AI_TUTOR_QWEN_PYTHON", str(DEFAULT_PYTHON))).expanduser()
        self.worker = Path(worker or __file__).resolve()
        self.check = check
        self.startup_timeout, self.timeout = startup_timeout, timeout
        self.proc = None
        self.buffer = bytearray()
        self.seq = 0
        self.ready = None

    def close(self):
        proc, self.proc = self.proc, None
        self.ready = None
        self.buffer.clear()
        if proc is None:
            return
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3)
        finally:
            for stream in (proc.stdin, proc.stdout):
                if stream is not None:
                    stream.close()

    def _wait(self, read, write, deadline):
        self.check()
        if self.proc is None or self.proc.poll() is not None:
            raise STTBackendError("Qwen worker exited")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise STTBackendError("Qwen worker timeout")
        return select.select(read, write, [], min(.1, remaining))[:2]

    def _read(self, deadline):
        fd = self.proc.stdout.fileno()
        while True:
            i = self.buffer.find(b"\n")
            if i >= 0:
                if i > MAX_REPLY:
                    raise STTBackendError("Oversized STT reply")
                raw = bytes(self.buffer[:i])
                del self.buffer[:i+1]
                try:
                    msg = json.loads(raw)
                except (ValueError, UnicodeError) as exc:
                    raise STTBackendError("Malformed STT reply") from exc
                if not isinstance(msg, dict):
                    raise STTBackendError("Invalid STT reply")
                return msg
            if len(self.buffer) > MAX_REPLY:
                raise STTBackendError("Oversized STT reply")
            ready, _ = self._wait([fd], [], deadline)
            if ready:
                chunk = os.read(fd, 65536)
                if not chunk:
                    raise STTBackendError("Qwen worker closed")
                self.buffer.extend(chunk)

    def _send(self, msg, deadline):
        data = memoryview(json.dumps(msg, ensure_ascii=True, separators=(",",":")).encode() + b"\n")
        if len(data) > MAX_REQUEST:
            raise STTBackendError("Oversized STT request")
        fd = self.proc.stdin.fileno()
        while data:
            _, ready = self._wait([], [fd], deadline)
            if ready:
                try:
                    count = os.write(fd, data)
                except BlockingIOError:
                    continue
                if not count:
                    raise STTBackendError("Qwen worker input closed")
                data = data[count:]

    def start(self):
        self.check()
        if self.proc is not None and self.proc.poll() is None:
            return self.ready
        self.close()
        if not self.python.is_file() or not self.worker.is_file():
            raise STTBackendError("Validated Qwen environment missing")
        # Restrict inherited environment to runtime and local HF cache paths.
        allowed = {"HOME","PATH","TMPDIR","LANG","LC_ALL","LC_CTYPE",
                   "HF_HOME","HF_HUB_CACHE","HUGGINGFACE_HUB_CACHE","XDG_CACHE_HOME"}
        env = {k:v for k,v in os.environ.items() if k in allowed}
        env.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
                   PYTHONUNBUFFERED="1", PYTHONNOUSERSITE="1",
                   AI_TUTOR_QWEN_MASK=os.environ.get("AI_TUTOR_QWEN_MASK","1"))
        try:
            self.proc = subprocess.Popen([str(self.python), "-u", str(self.worker), "--worker"],
                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.DEVNULL, env=env, bufsize=0)
            os.set_blocking(self.proc.stdin.fileno(), False)
            msg = self._read(time.monotonic()+self.startup_timeout)
            if (msg.get("event") != "ready" or msg.get("revision") != REVISION
                    or msg.get("versions") != VERSIONS):
                reason = msg.get("error", "unexpected startup event")
                raise STTBackendError("Qwen startup failed: "+str(reason)[:100])
            self.ready = msg
            return msg
        except BaseException:
            self.close()
            raise

    def recognize(self, audio, target, *, language_mode="auto"):
        import numpy as np
        if language_mode not in LANGUAGE_MODES:raise ValueError("Invalid STT language mode")
        self.last_decode_status = "unrecognized"
        self.check()
        x = np.asarray(audio, dtype=np.float32)
        if x.ndim != 1 or len(x) > RATE*MAX_SECONDS or not np.isfinite(x).all():
            raise STTBackendError("Invalid 16 kHz mono input")
        if len(x) < 2:
            return None
        pcm = (np.clip(x, -1, 1)*32767).astype("<i2")
        if pcm.min() == pcm.max():
            return None
        started = time.perf_counter()
        try:
            self.start()
            self.seq += 1
            rid = self.seq
            deadline = time.monotonic() + self.timeout
            request={"id":rid,"pcm":base64.b64encode(pcm.tobytes()).decode("ascii")}
            if language_mode!="auto":request["language_mode"]=language_mode
            self._send(request, deadline)
            msg = self._read(deadline)
            if msg.get("id") != rid or msg.get("event") != "result":
                raise STTBackendError("Qwen decode failed: "+str(msg.get("error","invalid reply"))[:100])
            text = msg.get("text")
            if not isinstance(text,str) or len(text)>MAX_TEXT or "\x00" in text:
                raise STTBackendError("Invalid STT text")
            text = text.strip()
            if not text:
                status=msg.get("mask_retry")
                if status=="error":self.last_decode_status="mask_error"
                elif status=="rejected":self.last_decode_status="unsupported_script"
                return None
            if not admissible_candidate(text,msg.get("language"),language_mode):
                self.last_decode_status = "mask_error" if msg.get("mask_retry")=="error" else "unsupported_script"
                return None
            self.last_decode_status = "recognized"
            language, source = language_hint(text,msg.get("language"))
            return Transcript(text,language,len(x)/RATE,time.perf_counter()-started,False,
                              {"backend":"qwen-pad","language_source":source,
                               "model_revision":REVISION,"confidence_calibrated":False,
                               "mask_recovered":msg.get("mask_retry")=="recovered",
                               "language_mode":language_mode,"decode_profile":msg.get("decode_profile","neutral")})
        except (BrokenPipeError, OSError, ValueError) as exc:
            self.close()
            raise STTBackendError("Qwen transport failure") from exc
        except BaseException:
            self.close()
            raise

class WhisperAuto:
    """Explicit alternate backend, not an automatic answer-conditioned fallback."""
    def __init__(self, recognizer):
        self.recognizer = recognizer

    def recognize(self, audio, target, *, language_mode="auto"):
        if language_mode not in LANGUAGE_MODES:raise ValueError("Invalid STT language mode")
        previous = self.recognizer.language
        try:
            self.recognizer.language = None if language_mode=="auto" else language_mode
            result = self.recognizer.transcribe(audio)
        finally:
            self.recognizer.language = previous
        if result is None or not result.text.strip():
            return None
        language, source = language_hint(result.text, result.language)
        return Transcript(result.text, language, result.audio_duration, result.processing_time,
                          False, {"backend":"whisper-auto","language_source":source,
                                  "confidence_calibrated":False})

def worker_main():
    # Keep stdout exclusively for the protocol; never log the audio/transcript.
    wire = sys.stdout
    def send(msg):
        wire.write(json.dumps(msg,ensure_ascii=True,separators=(",",":"))+"\n")
        wire.flush()
    with redirect_stdout(sys.stderr):
        try:
            import numpy as np
            import mlx.core as mx
            from huggingface_hub import snapshot_download
            from mlx_audio.stt.utils import load_model
            installed = {k:importlib.metadata.version(k) for k in VERSIONS}
            if installed != VERSIONS:
                raise RuntimeError("Pinned package version mismatch")
            path = Path(snapshot_download(REPO, revision=REVISION, local_files_only=True))
            if path.name != REVISION:
                raise RuntimeError("Pinned revision mismatch")
            model = load_model(str(path))
            use_mask=os.environ.get("AI_TUTOR_QWEN_MASK","1")=="1"
            profiles={}
            def decode_masked(audio,kwargs,mode):
                from qwen_language_mask import MaskSpec,install_sampler
                if mode not in profiles:
                    languages=tuple(LANGUAGE_NAMES.values()) if mode=="auto" else (LANGUAGE_NAMES[mode],)
                    profiles[mode]=(MaskSpec(model._tokenizer,model._eos_token_ids(),languages),{})
                spec,cache=profiles[mode]
                mx.random.seed(42)
                with install_sampler(model,mx,spec,"header-script",cache):
                    return model.generate(audio,**kwargs)
            send({"event":"ready","revision":REVISION,"versions":installed})
        except Exception as exc:
            send({"event":"error","error":type(exc).__name__})
            return 1
        while True:
            line = sys.stdin.buffer.readline(MAX_REQUEST+1)
            if not line:
                return 0
            if len(line)>MAX_REQUEST or not line.endswith(b"\n"):
                return 1
            rid = None
            try:
                request = json.loads(line)
                rid = request.get("id")
                mode=request.get("language_mode","auto")
                if (type(rid) is not int or set(request)-{"id","pcm","language_mode"}
                        or "pcm" not in request or mode not in LANGUAGE_MODES):
                    raise ValueError("Invalid request")
                pcm = base64.b64decode(request["pcm"], validate=True)
                if not 0<len(pcm)<=MAX_BYTES or len(pcm)%2:
                    raise ValueError("Invalid PCM")
                audio = np.frombuffer(pcm,dtype="<i2").astype(np.float32)/32768.
                audio = np.pad(audio,(1600,1600)).astype(np.float32,copy=False)
                # Same neutral settings and PCM as in the paired audit.
                kwargs=dict(language=None,temperature=0.0,top_p=1.0,top_k=0,
                            max_tokens=MAX_GENERATION_TOKENS,verbose=False)
                mask_retry=None
                profile="neutral"
                result=None
                if mode!="auto":
                    # One explicitly selected language, using the same weights.
                    # Header-only forcing is insufficient: mask body script too.
                    try:
                        result=decode_masked(audio,kwargs,mode)
                        profile=mode
                    except Exception:
                        mask_retry="error"
                else:
                    mx.random.seed(42)
                    result=model.generate(audio,**kwargs)
                text=getattr(result,"text","")
                if not isinstance(text,str) or len(text)>MAX_TEXT or "\x00" in text:
                    raise ValueError("Invalid model output")
                reported=getattr(result,"language",None)
                retry=retry_profile(text,reported,len(pcm)/(2*RATE)) if mode=="auto" and use_mask else None
                if retry is not None:
                    try:
                        candidate=decode_masked(audio,kwargs,retry)
                        recovered=candidate.text
                        candidate_language=getattr(candidate,"language",None)
                        # Avoid losing one part of an already recognizable mixed
                        # RU/EN turn merely to fit language metadata.
                        mixed=writing_scripts(text)=={"LATIN","CYRILLIC"}
                        preserves_mix=not mixed or writing_scripts(recovered)=={"LATIN","CYRILLIC"}
                        if admissible_candidate(recovered,candidate_language,retry) and preserves_mix:
                            result,text,reported=candidate,recovered,candidate_language
                            profile=retry
                            mask_retry="recovered"
                        else:
                            text=""
                            mask_retry="rejected"
                    except Exception:
                        text=""
                        mask_retry="error"
                if text.strip() and not admissible_candidate(text,reported,mode):
                    text=""
                    mask_retry=mask_retry or "rejected"
                msg={"event":"result","id":rid,"text":text,
                     "language":reported if isinstance(reported,str) else None}
                if mask_retry is not None:msg["mask_retry"]=mask_retry
                if profile!="neutral":msg["decode_profile"]=profile
                send(msg)
            except Exception as exc:
                send({"event":"error","id":rid,"error":type(exc).__name__})
    return 0

def smoke(paths,*,modes=("auto",)):
    import wave
    import numpy as np
    backend=QwenSTT()
    try:
        print("Worker:", backend.start())
        for path in paths:
            with wave.open(str(path),"rb") as w:
                if (w.getnchannels(),w.getsampwidth(),w.getframerate())!=(1,2,RATE):
                    raise ValueError("Expected mono PCM16 16 kHz WAV")
                audio=np.frombuffer(w.readframes(w.getnframes()),dtype="<i2").astype(np.float32)/32768.
            for mode in modes:
                result=backend.recognize(audio,"en",language_mode=mode)
                print(Path(path).name, mode, repr(result.text if result else ""),
                      round(result.processing_time*1000) if result else None, "ms",
                      result.diagnostics if result else backend.last_decode_status)
        return 0
    finally:
        backend.close()

if __name__=="__main__":
    if sys.argv[1:]==["--worker"]:
        raise SystemExit(worker_main())
    if len(sys.argv)>2 and sys.argv[1]=="--smoke":
        raise SystemExit(smoke(sys.argv[2:]))
    if len(sys.argv)>2 and sys.argv[1]=="--compare":
        raise SystemExit(smoke(sys.argv[2:],modes=LANGUAGE_MODES))
    raise SystemExit("Usage: course_qwen_runtime.py --smoke|--compare AUDIO.wav [AUDIO.wav ...]")
