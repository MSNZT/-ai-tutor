"""Bridge to the existing voice-first LocalVoiceIO, no new TTS/STT stack.

Point --voice-app-root at a separate checkout of voice-first/phase-1.
The independent course stays in its own checkout. Never import or mutate
the voice branch learner storage.
"""
import io
import sys
import wave
from pathlib import Path
from dataclasses import replace
from types import SimpleNamespace

class VoiceBranchIO:
    def __init__(self,config,*,read=input,write=print,speed=.95,measure=None,on_transcript=None,confirm_always=False,beta_silence_ms=None,auto_retry_uncertain=False,manual_port=None):
        from ai_tutor.tutor.voice_learning import LocalVoiceIO
        self.io=LocalVoiceIO(SimpleNamespace(profile={"voice":"daniel"}),config)
        self.read,self.write=read,write
        self.measure=measure or (lambda stage,operation:operation())
        self.on_transcript=on_transcript or (lambda text,automatic:None)
        self.confirm_always=confirm_always
        self.beta_silence_ms=beta_silence_ms
        self.auto_retry_uncertain=auto_retry_uncertain
        self.capture_status="idle"
        self.guided_short=False
        self.guided_active=False
        self.manual_port=manual_port
        self.io.set_speed(speed)
    def speak(self,text):
        self.write("Собеседник: "+text)
        self.measure("tts",lambda:self.io.speak(text))
    def capture(self):
        # Use the existing microphone and recognizer; keep the actual captured
        # PCM in memory. Confirm uncertain transcription, don't fake acoustic
        # evidence from a corrected transcript.
        self.capture_status="silence"
        from ai_tutor.audio.processing import pcm16
        if self.manual_port is not None:
            from course_recorder import record_manual
            raw=self.measure("microphone",lambda:record_manual(self.io.mic,self.manual_port))
        elif self.beta_silence_ms is not None:
            from course_recorder import record_beta
            raw=self.measure("microphone",lambda:record_beta(self.io.mic,silence_ms=self.beta_silence_ms))
        else:
            raw=self.measure("microphone",lambda:self.io.mic.record(wait_seconds=8))
        if raw is None or not len(raw):
            self.write("Речь не распознана; попытка остаётся открытой.")
            return None
        self.capture_status="unrecognized"
        result=self.measure("stt",lambda:self.io.stt.recognize(raw,"en"))
        if self.guided_short:
            from course.short_transcript import short_english_candidate
            result=short_english_candidate(self.io.stt,raw,result,self.measure)
        text=result.text.strip() if result is not None else ""
        if not text and self.manual_port is None and not self.guided_short:
            self.write("Не удалось распознать речь; попробуй ещё раз.")
            return None
        if not text:
            self.write("Не удалось распознать запись. Можно исправить расшифровку или перезаписать.")
        self.write("Распознано: "+text)
        # One-word ASR is particularly ambiguous. Always show the actual
        # transcript for review in a guided short response; never substitute
        # the exercise answer or use STT as pronunciation scoring.
        needs_short_review=self.guided_short and len(raw)<=16000*3
        automatic=bool(text and getattr(result,"auto_acceptable",False)) and not self.confirm_always and not needs_short_review
        self.on_transcript(text,automatic)
        if not automatic and self.auto_retry_uncertain and not self.confirm_always and not needs_short_review and self.manual_port is None:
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
            w.writeframes(pcm16(raw).tobytes())
        # Existing HuBERT feedback is advisory only. Never copy its status to
        # the course's acoustic rating.
        # A failed optional phoneme hint must not invalidate an otherwise
        # usable response. Unreviewed auto-ASR never drives phoneme advice.
        if not (self.guided_active and automatic):
            try:
                feedback=self.measure("phoneme_hint",lambda:self.io.pronunciation.assess_transcript(text,raw))
                if feedback and feedback.status not in ("unavailable","not_english"):
                    self.write("Фонемная подсказка (не оценка): "+feedback.text)
            except Exception:
                self.write("Фонемная подсказка недоступна. Произношение не оценено.")
            finally:
                try:
                    self.io.pronunciation.release()
                except Exception:
                    self.write("Фонемная подсказка: не удалось освободить модель.")
        self.capture_status="recognized"
        sample={"wav":buf.getvalue(),"text":text,"confirmed":True}
        if self.guided_active:
            sample["transcript_reviewed"]=not automatic
        return sample
    def close(self):
        self.io.release_pronunciation()

def enable_voice_checkout(path):
    root=Path(path).resolve()
    src=root/"src"
    required=("ai_tutor/inference/supertonic_tts.py","ai_tutor/tutor/voice_learning.py",
              "ai_tutor/inference/pronunciation.py")
    if not all((src/p).is_file() for p in required):
        raise ValueError("Expected voice-first checkout with SuperTonic and pronunciation support")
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
