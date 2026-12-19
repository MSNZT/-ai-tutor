"""Beta capture using the existing Silero VAD, without mutating its branch."""
import math
from collections import deque
from course.voice_endpoint import EndOfTurn

MAX_SECONDS=60

def record_beta(mic,*,wait_seconds=8,silence_ms=2500,on_ready=None):
    import numpy as np
    import sounddevice as sd
    from ai_tutor.audio.vad import (SAMPLE_RATE,FRAME_SIZE,FRAME_MS,PRE_ROLL_MS,
                                   MIN_SPEECH_MS,START_FRAMES)
    from ai_tutor.audio.interruption import interrupted
    end=EndOfTurn(silence_ms=silence_ms,frame_ms=FRAME_MS,max_seconds=MAX_SECONDS)
    pre=deque(maxlen=math.ceil(PRE_ROLL_MS/FRAME_MS))
    frames=[]
    idle=0
    start_count=0
    speech=0
    started=False
    min_speech=math.ceil(MIN_SPEECH_MS/FRAME_MS)
    idle_limit=math.ceil(wait_seconds*1000/FRAME_MS)
    mic.last_speech_s=0.
    mic.vad.reset()
    with sd.InputStream(samplerate=SAMPLE_RATE,blocksize=FRAME_SIZE,channels=1,
                        dtype="float32",device=mic.device) as stream:
        if on_ready is not None:on_ready()
        while True:
            if interrupted():
                stream.abort()
                return None
            data,overflow=stream.read(FRAME_SIZE)
            if interrupted():
                stream.abort()
                return None
            if overflow:
                return None
            frame=data[:,0].copy()
            prob=mic.vad.probability(frame)
            strong=prob>=mic.threshold
            if not started:
                idle+=1
                if idle>idle_limit:
                    return None
                pre.append((frame,strong))
                start_count=start_count+1 if strong else 0
                if start_count>=START_FRAMES:
                    started=True
                    frames=[x[0] for x in pre]
                    speech=sum(x[1] for x in pre)
                    end.reset()
                    end.total=len(frames)
                continue
            frames.append(frame)
            speech+=int(strong)
            reason=end.push(prob<mic.end_threshold)
            if reason:
                if speech>=min_speech:
                    # At the safety limit do not silently submit a cut-off answer.
                    # Retain short trailing silence only; internal pauses are preserved.
                    if reason=="limit" and end.quiet<math.ceil(silence_ms/FRAME_MS):
                        return None
                    trim=max(0,end.quiet-5)
                    if trim:
                        frames=frames[:-trim]
                    mic.last_speech_s=speech*FRAME_SIZE/SAMPLE_RATE
                    return np.concatenate(frames) if frames else None
                started=False
                frames=[]
                pre.clear()
                speech=0
                start_count=0
                end.reset()
                mic.vad.reset()

def record_manual(mic,port):
    """Record without VAD endpoint/start gate. Preserve quiet short words.

    Silence cannot submit. Limit discards the incomplete recording.
    Edge trimming uses soft energy/VAD only; internal pauses are untouched.
    """
    import numpy as np
    import sounddevice as sd
    from ai_tutor.audio.vad import SAMPLE_RATE,FRAME_SIZE,FRAME_MS,PRE_ROLL_MS
    from ai_tutor.audio.interruption import interrupted
    from course.voice_endpoint import ManualEnd
    end=ManualEnd(math.floor(MAX_SECONDS*1000/FRAME_MS))
    frames=[]
    audible=[]
    mic.last_speech_s=0.
    mic.vad.reset()
    with sd.InputStream(samplerate=SAMPLE_RATE,blocksize=FRAME_SIZE,channels=1,
                        dtype="float32",device=mic.device) as stream:
        token=port.open_capture()
        try:
            while True:
                if interrupted():
                    port.checkpoint()
                    return None
                data,overflow=stream.read(FRAME_SIZE)
                if overflow:
                    return None
                frame=data[:,0].copy()
                prob=mic.vad.probability(frame)
                # No minimum speech duration in this explicit recording mode.
                # A quiet consonant or isolated vowel may be shorter than
                # Silero's normal onset threshold.
                frames.append(frame)
                if prob>=mic.end_threshold or float(np.max(np.abs(frame)))>=.008:
                    audible.append(len(frames)-1)
                reason=end.push(port.capture_requested(token))
                if reason=="limit":
                    return None
                if reason=="submitted":
                    if not audible:
                        return None
                    margin=math.ceil(PRE_ROLL_MS/FRAME_MS)
                    lo=max(0,audible[0]-margin)
                    hi=min(len(frames),audible[-1]+margin+1)
                    mic.last_speech_s=len(audible)*FRAME_SIZE/SAMPLE_RATE
                    return np.concatenate(frames[lo:hi])
        finally:
            port.close_capture(token)
