"""Course-side local PCM bridge. No MLX Audio imports in the voice checkout.

One synchronous caller owns the worker and device. Interruption is checked
while reading, writing and draining. Failed/cancelled workers are discarded.
A failed turn may fall back only before any samples have reached a player.
"""
import json
import hashlib
import tempfile
import os
from pathlib import Path
import select
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
VOICES=("daniel-friendly","puck")
DEFAULT_PY=Path.home()/"ai-tutor-validation/tts-benchmark/.venv-mlx/bin/python"
DEFAULT_PUCK=Path.home()/"ai-tutor-validation/voices/puck.wav"
MAX_HEADER=65536
MAX_PCM=1024**2
MAX_SECONDS=180

class WorkerError(RuntimeError):pass

class VoxClient:
    def __init__(self,daniel,puck=None,python=None,*,check=lambda:None,worker=None,timeout=30):
        self.python=Path(python or os.environ.get("AI_TUTOR_VOX_PYTHON",str(DEFAULT_PY))).expanduser()
        self.daniel=Path(os.environ.get("AI_TUTOR_VOX_DANIEL",str(daniel))).expanduser()
        self.puck=Path(puck or os.environ.get("AI_TUTOR_VOX_PUCK",str(DEFAULT_PUCK))).expanduser()
        self.worker=Path(worker or ROOT/"scripts/course_vox_worker.py")
        self.check=check
        self.timeout=timeout
        self.proc=None
        self.buffer=bytearray()
        self.seq=0
        self.ready=None
    def close(self):
        proc,self.proc=self.proc,None
        self.ready=None
        self.buffer.clear()
        if proc is None:return
        try:
            if proc.poll() is None:
                proc.terminate()
                try:proc.wait(timeout=2)
                except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=3)
        finally:
            for stream in (proc.stdin,proc.stdout):
                if stream is not None:stream.close()
    def _read(self,deadline):
        self.check()
        if self.proc is None:raise WorkerError("No TTS worker")
        remaining=deadline-time.monotonic()
        if remaining<=0:raise WorkerError("TTS worker timeout")
        fd=self.proc.stdout.fileno()
        ready,_,_=select.select([fd],[],[],min(.1,remaining))
        if not ready:return
        data=os.read(fd,65536)
        if not data:raise WorkerError("TTS worker ended")
        self.buffer.extend(data)
    def _message(self,timeout):
        deadline=time.monotonic()+timeout
        while True:
            i=self.buffer.find(b"\n")
            if i>=0:
                if i>MAX_HEADER:raise WorkerError("Oversized worker header")
                raw=bytes(self.buffer[:i]);del self.buffer[:i+1]
                break
            if len(self.buffer)>MAX_HEADER:raise WorkerError("Oversized worker header")
            self._read(deadline)
        try:
            msg=json.loads(raw)
        except (ValueError,UnicodeError) as exc:raise WorkerError("Malformed worker header") from exc
        if not isinstance(msg,dict):raise WorkerError("Invalid worker event")
        if msg.get("event")=="error":
            raise WorkerError("TTS worker error: "+str(msg.get("error","unknown"))[:100])
        return msg
    def _payload(self,n,timeout):
        if type(n) is not int or not 0<n<=MAX_PCM:raise WorkerError("Invalid PCM byte length")
        deadline=time.monotonic()+timeout
        while len(self.buffer)<n:self._read(deadline)
        data=bytes(self.buffer[:n]);del self.buffer[:n]
        return data
    def start(self):
        self.check()
        if self.proc is not None and self.proc.poll() is None:return self.ready
        self.close()
        if not self.python.is_file():raise WorkerError("Validated VoxCPM2 environment not found")
        if not self.daniel.is_file() or not self.puck.is_file():raise WorkerError("Approved voice reference missing")
        env=os.environ.copy()
        # The TTS subprocess never needs credentials or an application DB.
        for key in list(env):
            if key.endswith("_API_KEY") or key in ("HF_TOKEN","AI_TUTOR_HOME","PYTHONPATH","VIRTUAL_ENV"):
                env.pop(key,None)
        env.update(HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1",PYTHONUNBUFFERED="1")
        self.proc=subprocess.Popen([str(self.python),"-u",str(self.worker),
                                   "--daniel",str(self.daniel),"--puck",str(self.puck)],
                                   stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=sys.stderr,
                                   env=env,bufsize=0,cwd=ROOT)
        try:
            msg=self._message(180)
            if msg.get("event")!="ready" or msg.get("pid")!=self.proc.pid:
                raise WorkerError("Unexpected worker startup event")
            self.ready=msg
            return msg
        except BaseException:
            self.close()
            raise
    def synthesize(self,text,voice,sink):
        import numpy as np
        if voice not in VOICES or not isinstance(text,str) or not 1<=len(text)<=4000 or "\x00" in text:
            raise ValueError("Invalid VoxCPM2 request")
        self.start()
        self.seq+=1
        rid=self.seq
        frames=0;rate=None
        start=time.perf_counter();first=None
        try:
            command=json.dumps({"action":"speak","id":rid,"voice":voice,"text":text},ensure_ascii=True).encode()+b"\n"
            # FileIO.write may be partial, particularly for Unicode input.
            pending=memoryview(command)
            while pending:
                self.check()
                n=self.proc.stdin.write(pending)
                if not n:raise WorkerError("Cannot send synthesis request")
                pending=pending[n:]
            while True:
                self.check()
                if time.perf_counter()-start>180:raise WorkerError("Utterance timeout")
                msg=self._message(self.timeout)
                if msg.get("id")!=rid:raise WorkerError("Wrong synthesis request ID")
                if msg.get("event")=="pcm":
                    n=msg.get("frames");sr=msg.get("rate")
                    if (type(n) is not int or n<=0 or type(sr) is not int or sr!=48000
                        or msg.get("bytes")!=n*4 or frames+n>sr*MAX_SECONDS
                        or (rate is not None and rate!=sr)):
                        raise WorkerError("Invalid PCM format or frame count")
                    data=self._payload(n*4,self.timeout)
                    pcm=np.frombuffer(data,dtype="<f4")
                    if not np.isfinite(pcm).all() or np.max(np.abs(pcm))>1.001:
                        raise WorkerError("Invalid PCM signal")
                    rate=sr;frames+=n
                    if first is None:first=time.perf_counter()-start
                    self.check()
                    sink(pcm,sr)
                elif msg.get("event")=="done":
                    if (not frames or msg.get("frames")!=frames or msg.get("rate")!=rate
                        or not isinstance(msg.get("max_abs_delta"),(int,float))
                        or not 0<=msg["max_abs_delta"]<=.001):
                        raise WorkerError("Missing or inconsistent final PCM/oracle")
                    return dict(msg,first_received_s=first,bridge_total_s=time.perf_counter()-start)
                else:raise WorkerError("Unknown TTS worker event")
        except BaseException:
            self.close()
            raise

class VoxSpeech:
    def __init__(self,client,voice,*,check,interrupted,remote_player=None,notice=lambda _:None,cache_dir=None):
        if voice not in VOICES:raise ValueError("Unknown Vox voice")
        self.client,self.voice=client,voice
        self.check,self.interrupted=check,interrupted
        self.remote_player,self.notice=remote_player,notice
        self.cache_dir=Path(cache_dir) if cache_dir is not None and remote_player is not None else None
        if self.cache_dir is not None:self.cache_dir.mkdir(mode=0o700,parents=True,exist_ok=True)
        self.disabled=False
        self.last_metrics={}
    def close(self):self.client.close()
    def speak(self,text,speed,fallback):
        import numpy as np
        from ai_tutor.audio.processing import prepare_text
        from ai_tutor.audio.tempo import stretch
        from voxcpm2_native_stream_validation import DrainPlayback
        self.check()
        if self.disabled:
            self.last_metrics={"device_mode":"supertonic-fallback","disabled":True}
            return fallback(text)
        clean=prepare_text(text).strip()
        if not any(c.isalnum() for c in clean):return
        started=time.perf_counter()
        player=None;parts=[];started_output=False
        # Do not apply a stateless time-stretch independently to each PCM
        # patch: that would recreate the earlier audible boundary regression.
        buffered=abs(float(speed)-1.)>1e-6 or self.remote_player is not None
        def put(pcm,rate):
            nonlocal player,started_output
            self.check()
            if buffered:
                parts.append(pcm.copy())
                return
            if player is None:player=DrainPlayback(rate,started)
            started_output=True
            player.put(np.ascontiguousarray(pcm*.8,dtype=np.float32))
        target=None; cached=None
        if self.cache_dir is not None:
            key=hashlib.sha256(json.dumps([1,self.voice,float(speed),clean],ensure_ascii=False).encode()).hexdigest()
            target=self.cache_dir/(key+".npy")
            if target.is_file():
                try:
                    if target.stat().st_size>48000*MAX_SECONDS*4+4096:raise ValueError("Cache size")
                    candidate=np.load(target,allow_pickle=False)
                    if candidate.dtype!=np.float32 or candidate.ndim!=1 or not 0<len(candidate)<=48000*MAX_SECONDS or not np.isfinite(candidate).all() or np.max(np.abs(candidate))>1.001:
                        raise ValueError("Invalid cached PCM")
                    cached=candidate
                except (OSError,ValueError,EOFError):
                    cached=None
        try:
            if cached is None:
                metrics=self.client.synthesize(clean,self.voice,put)
                metrics["cache_hit"]=False
            else:
                metrics={"cache_hit":True,"frames":len(cached),"rate":48000}
            self.check()
            if buffered:
                if cached is None:
                    audio=np.concatenate(parts)
                    if abs(float(speed)-1.)>1e-6:audio=stretch(audio,48000,speed)
                    audio=np.ascontiguousarray(audio*.8,dtype=np.float32)
                else:
                    audio=cached
                if self.remote_player is not None:
                    player=self.remote_player()
                    started_output=True
                    player.push(audio,48000)
                    player.finish()
                    self.check()
                    metrics["device_mode"]="remote-buffered"
                else:
                    player=DrainPlayback(48000,started)
                    started_output=True
                    player.put(audio)
                    metrics["device_mode"]="whole-tempo"
            else:metrics["device_mode"]="incremental"
            if isinstance(player,DrainPlayback):
                player.seal()
                deadline=time.monotonic()+MAX_SECONDS+15
                while not player.finished.wait(.1):
                    self.check()
                    if time.monotonic()>deadline:raise WorkerError("Audio drain timed out")
                self.check()
                metrics["device"]=player.await_drain(1)
                expected=len(audio) if buffered else metrics["frames"]
                if metrics["device"]["output_frames"]!=expected:raise WorkerError("Device frame count mismatch")
                if metrics["device"]["device_underflows"] or metrics["device"]["starvation_s"]>0:
                    self.notice("Озвучивание: обнаружен разрыв вывода звука.")
            if target is not None and cached is None:
                # Store only a successfully delivered, validated utterance.
                tmp=None
                try:
                    with tempfile.NamedTemporaryFile(dir=self.cache_dir,suffix=".npy",delete=False) as handle:
                        tmp=Path(handle.name)
                        np.save(handle,audio,allow_pickle=False)
                    os.replace(tmp,target)
                except OSError:
                    pass
                finally:
                    if tmp is not None:tmp.unlink(missing_ok=True)
            metrics["total_s"]=time.perf_counter()-started
            self.last_metrics=metrics
            print("Vox output: "+json.dumps(metrics,ensure_ascii=False),flush=True)
        except Exception as exc:
            # Stop the device first on cancellation, not after worker teardown.
            try:
                if player is not None:player.close()
            finally:
                player=None
                self.client.close()
            if self.interrupted():self.check()
            # If output may already have reached speakers, never replay the
            # whole sentence in another voice on top of it.
            self.disabled=True
            self.last_metrics={"error":type(exc).__name__,"partial_output":started_output}
            if started_output:
                self.notice("Озвучивание: ответ прерван из-за ошибки. Следующая реплика — резервным голосом.")
                raise
            self.notice("Озвучивание: VoxCPM2 недоступен, использую резервный голос.")
            return fallback(text)
        finally:
            if player is not None:player.close()
