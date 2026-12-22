"""Голосовой адаптер независимого курса к runtime в src/ai_tutor.

По умолчанию runtime находится в том же проекте. Явный путь позволяет
диагностировать старое окружение без изменения или чтения его учебной БД.
"""
import io
import os
import sys
import wave
from pathlib import Path
from dataclasses import replace
from types import SimpleNamespace

class ResidentRemoteIO:
    """Remote capture never needs a local microphone or a second TTS engine."""
    def __init__(self,config,client,play):
        from ai_tutor.inference.stt import SpeechToText
        self.stt=SpeechToText()
        self.client,self.play=client,play
        self.voice=config.tts_voice or "M1"
        self.pause=round(config.tts_switch_pause*1000)
        self.speed=.95
        self.last_voice_metrics={}
    def set_speed(self,value):
        from ai_tutor.audio.tempo import speech_rate
        self.speed=speech_rate(value)
    def speech(self,text):
        from course_tts_service import Speech
        return Speech(text,self.voice,self.speed,self.pause)
    def speak(self,text):
        from time import perf_counter
        started=perf_counter()
        raw=self.client.render(self.speech(text))
        generated=perf_counter()-started
        self.play(raw)
        self.last_voice_metrics={"first_generated_s":generated,"total_s":perf_counter()-started,
                                 "cache_hits":int(self.client.last_cached),"resident_tts":True}
    def prefetch(self,texts):
        self.client.warm([self.speech(t) for t in texts])
    def cancel_warm(self):
        self.client.cancel_warm()
    def close(self):
        self.client.cancel()

class VoiceBranchIO:
    def __init__(self,config,*,read=input,write=print,speed=.95,measure=None,on_transcript=None,confirm_always=False,beta_silence_ms=None,auto_retry_uncertain=False,manual_port=None,remote_capture=None,remote_player=None,capture_observer=None,vad_ready=None,tts_backend='supertonic',vox_voice='daniel-friendly',tts_notice=None,beta_tts_cache=None,resident_client=None,resident_play=None):
        # Keep the existing backend as the default until the real Mac smoke
        # and course acceptance pass. Never silently change backend on errors.
        self.stt_backend=os.environ.get("AI_TUTOR_STT_BACKEND","whisper-current")
        if self.stt_backend not in ("qwen","whisper-auto","whisper-current"):
            raise ValueError("Unknown course STT backend")
        # LocalVoiceIO constructs Parakeet eagerly, but its Whisper wrapper
        # loads no weights until transcribe(). Avoid instantiating a second
        # ASR model before replacing that wrapper with the selected backend.
        if self.stt_backend in ("qwen","whisper-auto") and config.stt_backend!="whisper":
            config=replace(config,stt_backend="whisper")
        self.resident_client=resident_client
        if resident_client is not None:
            if remote_capture is None or resident_play is None or tts_backend!="supertonic":
                raise ValueError("Resident speech requires remote SuperTonic")
            # No eager LocalVoiceIO constructor: the service owns synthesis,
            # this lesson owns recognition.
            if self.stt_backend!="qwen":
                import mlx.core as mx
                mx.set_cache_limit(config.cache_bytes)
            self.io=ResidentRemoteIO(config,resident_client,resident_play)
        else:
            from ai_tutor.tutor.voice_learning import LocalVoiceIO
            # Course mode cannot initialise the legacy acoustic evaluator.
            from inspect import signature
            kwargs={"enable_pronunciation":False} if "enable_pronunciation" in signature(LocalVoiceIO).parameters else {}
            self.io=LocalVoiceIO(SimpleNamespace(profile={"voice":"daniel"}),config,**kwargs)
        if self.stt_backend=="qwen":
            from ai_tutor.audio.interruption import check
            from course_qwen_runtime import QwenSTT
            self.io.stt=QwenSTT(check=check)
        elif self.stt_backend=="whisper-auto":
            from course_qwen_runtime import WhisperAuto
            self.io.stt=WhisperAuto(self.io.stt)
        self.read,self.write=read,write
        self.measure=measure or (lambda stage,operation:operation())
        self.on_transcript=on_transcript or (lambda text,automatic:None)
        self.confirm_always=confirm_always
        self.beta_silence_ms=beta_silence_ms
        self.auto_retry_uncertain=auto_retry_uncertain
        self.capture_status="idle"
        self.guided_short=False
        self.guided_spelling=False
        self.guided_active=False
        self.manual_port=manual_port
        self.remote_capture=remote_capture
        self.capture_observer=capture_observer
        self.vad_ready=vad_ready
        if remote_player is not None:self.io.player_factory=remote_player
        self.io.set_speed(speed)
        self.vox=None
        if tts_backend=="voxcpm2":
            from ai_tutor.audio.interruption import check,interrupted
            from course_vox_runtime import VoxClient,VoxSpeech
            client=VoxClient(Path(config.voices)/"daniel.wav",check=check)
            self.vox=VoxSpeech(client,vox_voice,check=check,interrupted=interrupted,
                               remote_player=remote_player,notice=tts_notice or self.write,cache_dir=beta_tts_cache)
        elif tts_backend!="supertonic":
            raise ValueError("Unknown course TTS backend")
    def speak(self,text):
        self.write("Собеседник: "+text)
        return self.speak_hidden(text)
    def speak_hidden(self,text):
        """Play assessment audio without writing its source to the dialogue log."""
        if self.vox is None:
            self.measure("tts",lambda:self.io.speak(text))
        else:
            def speak_vox():
                try:
                    return self.vox.speak(text,self.io.speed,self.io.speak)
                finally:
                    self.io.last_voice_metrics=dict(self.vox.last_metrics)
            self.measure("tts",speak_vox)
    def prefetch(self,texts):
        if self.resident_client is not None:
            self.io.prefetch(texts)
    def capture(self,*,allow_text=False,allow_question=False,diagnostic=False):
        # Use the existing microphone and recognizer; keep the actual captured
        # PCM in memory. Confirm uncertain transcription, don't fake acoustic
        # evidence from a corrected transcript.
        if diagnostic and (allow_text or allow_question or self.guided_active or self.guided_short or self.guided_spelling):
            raise ValueError("Diagnostic capture cannot use guided or written help")
        self.capture_status="silence"
        from ai_tutor.audio.processing import pcm16
        if self.remote_capture is not None:
            remote=self.remote_capture
            try:
                raw=self.measure("microphone",lambda:remote(allow_text=allow_text,allow_question=allow_question)) if (allow_text or allow_question) else self.measure("microphone",remote)
            finally:
                # A warm job must yield before STT/LLM, including pause,
                # discard and typed questions. Completed audio stays cached.
                if getattr(self,"resident_client",None) is not None:
                    self.io.cancel_warm()
            if isinstance(raw,dict):
                mode=raw.get("input_mode")
                if not ((mode=="written" and allow_text) or (mode=="question" and allow_question)):
                    return None
                text=raw.get("text")
                if raw.get("confirmed") is not True or not isinstance(text,str) or not text.strip() or len(text)>1000:
                    return None
                self.capture_status=mode
                return {"input_mode":mode,"text":text.strip(),"confirmed":True}
        elif self.manual_port is not None:
            from course_recorder import record_manual
            raw=self.measure("microphone",lambda:record_manual(self.io.mic,self.manual_port))
        elif self.beta_silence_ms is not None:
            from course_recorder import record_beta
            raw=self.measure("microphone",lambda:record_beta(self.io.mic,silence_ms=self.beta_silence_ms,**({"on_ready":self.vad_ready} if self.vad_ready is not None else {})))
        else:
            raw=self.measure("microphone",lambda:self.io.mic.record(wait_seconds=8))
        if raw is None or not len(raw):
            if self.capture_observer is not None:self.capture_observer(None)
            self.write("Речь не распознана; попытка остаётся открытой.")
            return None
        from course.short_transcript import has_pcm_variation
        try:
            pcm=pcm16(raw)
        except ValueError:
            self.capture_status="technical_error"
            self.write("Запись не удалось обработать; попробуй ещё раз.")
            return None
        if self.capture_observer is not None:self.capture_observer(pcm.astype("<i2",copy=False).tobytes())
        if not has_pcm_variation(pcm):
            self.write("В записи тишина; попытка остаётся открытой.")
            return None
        self.capture_status="unrecognized"
        from course_qwen_runtime import STTBackendError
        try:
            result=self.measure("stt",lambda:self.io.stt.recognize(raw,"en"))
        except STTBackendError:
            self.capture_status="technical_error"
            self.write("Распознавание временно недоступно; попытка остаётся открытой.")
            return None
        legacy=getattr(self,"stt_backend","whisper-current")=="whisper-current"
        if legacy and self.guided_short:
            from course.short_transcript import short_english_candidate
            result=short_english_candidate(self.io.stt,raw,result,self.measure)
        if legacy and self.guided_spelling:
            from course.short_transcript import spelling_candidate
            result=spelling_candidate(self.io.stt,raw,result,self.measure)
        text=result.text.strip() if result is not None else ""
        if not text or not any(c.isalnum() for c in text):
            # Punctuation-only/noise output carries no lexical evidence.
            # There is no transcript to confirm or edit. Keep the same task
            # open, without an extra confirmation dialog or learner penalty.
            if getattr(self.io.stt,"last_decode_status",None)=="mask_error":
                self.capture_status="technical_error"
                self.write("Не удалось выполнить повтор распознавания. Попробуй ещё раз.")
            elif getattr(self.io.stt,"last_decode_status",None)=="unsupported_script":
                self.capture_status="unsupported_script"
                self.write("Не удалось разобрать речь на русском или английском. Попробуй ещё раз.")
            else:
                self.write("Не удалось распознать речь; попробуй ещё раз.")
            return None
        if diagnostic:
            # The independent executor will explicitly ask whether this
            # immutable candidate matches what was said. No correction field.
            buf=io.BytesIO()
            with wave.open(buf,"wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(16000)
                w.writeframes(pcm.astype("<i2",copy=False).tobytes())
            self.capture_status="recognized"
            return {"wav":buf.getvalue(),"text":text,"confirmed":False,
                    "stt_mask_recovered":bool((getattr(result,"diagnostics",None) or {}).get("mask_recovered"))}
        self.write("Распознано: "+text)
        # A nonempty short English candidate may be passed to the exact
        # guided matcher without a second tap. A mismatch or an open answer
        # is still reviewed there; no acoustic or independent mastery credit.
        from course.short_transcript import transcript_policy
        needs_short_review=self.guided_short and len(raw)<=16000*3
        automatic=transcript_policy(result,guided_active=self.guided_active,
                                    guided_short=needs_short_review,confirm_always=self.confirm_always)
        # In a guided exercise the planner, not the ASR transport, decides
        # whether a provisional transcript needs human review. Keep explicit
        # always-confirm settings and spelling protected.
        if (getattr(self,"stt_backend","whisper-current")=="qwen" and self.guided_active
                and allow_question and not self.confirm_always and not self.guided_spelling):
            automatic=True
        if self.guided_spelling and (getattr(result,"diagnostics",None) or {}).get("spelling_segments"):
            automatic=False
        # Provisional callback is for the confirmation request and synthetic ASR metrics only.
        self.on_transcript(text,automatic)
        if not automatic and self.auto_retry_uncertain and not self.confirm_always and not needs_short_review and self.manual_port is None and self.remote_capture is None:
            self.write("Неуверенное распознавание; повтори фразу.")
            return None
        if not automatic:
            confirmed=self.measure("transcript_confirmation",lambda:self.read("Enter — верно; исправь текст; /quit — отмена: ")).strip()
            if confirmed in ("/quit","/discard"):
                self.capture_status="discarded"
                return None
            if confirmed:
                text=confirmed
        if not text.strip():
            return None
        buf=io.BytesIO()
        with wave.open(buf,"wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(pcm.tobytes())
        # Ordinary course/free dialogue never invokes experimental phonetics.
        self.capture_status="recognized"
        sample={"wav":buf.getvalue(),"text":text,"confirmed":True,"automatic":automatic}
        if self.guided_active:
            sample["transcript_reviewed"]=not automatic
            if (getattr(result,"diagnostics",None) or {}).get("mask_recovered"):
                sample["stt_mask_recovered"]=True
        return sample
    def close(self):
        try:
            if getattr(self,'vox',None) is not None:self.vox.close()
        finally:
            try:
                closer=getattr(self.io.stt,"close",None)
                if closer is not None:closer()
            finally:
                if self.resident_client is not None:self.io.close()
                else:self.io.release_pronunciation()

def enable_voice_checkout(path):
    root=Path(path).resolve()
    src=root/"src"
    required=("ai_tutor/inference/supertonic_tts.py","ai_tutor/tutor/voice_learning.py")
    if not all((src/p).is_file() for p in required):
        raise ValueError("В указанном корне нет runtime SuperTonic (src/ai_tutor)")
    if any(n=="ai_tutor" or n.startswith("ai_tutor.") for n in sys.modules):
        raise ValueError("Select voice checkout before importing app modules")
    import os
    os.environ["AI_TUTOR_HOME"]=str(root)
    sys.path.insert(0,str(src))
    return root

def capture_limit_seconds(root):
    """Read the actual branch recorder bound without importing audio models."""
    import ast
    path=Path(root)/"src"/"ai_tutor"/"audio"/"vad.py"
    tree=ast.parse(path.read_text(encoding="utf-8"))
    values=[]
    for node in tree.body:
        if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=="MAX_RECORD_SECONDS" for t in node.targets):
            values.append(ast.literal_eval(node.value))
    if len(values)!=1 or type(values[0]) is not int or not 1<=values[0]<=300:
        raise ValueError("Cannot establish voice checkout capture duration")
    return values[0]

def human_review(payload,play,*,read=input,write=print):
    """Local supervised pilot only. Never use an LLM as this reviewer."""
    write("\nПроверка человеком: "+payload["criterion"])
    if payload["turns"]:
        for turn in payload["turns"]:
            write(turn["role"]+": "+turn["text"])
    play(payload["wav"])
    ratings={}
    choices={"1":"demonstrated","2":"partial","3":"not_demonstrated","0":"ungraded"}
    for dimension in payload["dimensions"]:
        while True:
            answer=read(dimension+" [1 подтверждено, 2 частично, 3 нет, 0 не оценено, q отложить]: ").strip()
            if answer=="q":
                return None
            if answer in choices:
                ratings[dimension]=choices[answer]
                break
    notes=read("Конкретное основание оценки (по записи, не только транскрипту): ").strip()
    if not notes:
        return None
    return {"ratings":ratings,"notes":notes}


class LocalPracticeRenderer:
    """Lazy local SuperTonic, English only, ephemeral WAV bytes.

    Intentionally separate from tutor speech: no transcript printing, no
    cloud, no microphone, no persistent output and no arbitrary SSML.
    """
    def __init__(self):
        self.backend=None

    def __call__(self,text):
        import numpy as np
        if self.backend is None:
            from ai_tutor.inference.supertonic_tts import SupertonicTTS
            self.backend=SupertonicTTS("M1")
            self.backend.set_speed(.95)
        chunks=[]
        rate=None
        for audio,current in self.backend.stream(text,language="en"):
            if rate is not None and current!=rate:
                raise ValueError("Synthesis sample rate changed")
            rate=current
            samples=np.asarray(audio,dtype=np.float32).reshape(-1)
            if not np.all(np.isfinite(samples)):
                raise ValueError("Invalid synthesized samples")
            chunks.append(samples)
        if not chunks or not rate:
            raise ValueError("Synthesis returned no frames")
        samples=np.concatenate(chunks)
        if len(samples)>60*rate or np.max(np.abs(samples))>1.0:
            raise ValueError("Invalid synthesized signal")
        out=io.BytesIO()
        with wave.open(out,"wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(np.rint(samples*32767).astype("<i2").tobytes())
        return out.getvalue()
