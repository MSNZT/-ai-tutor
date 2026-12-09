import math
from dataclasses import dataclass
from time import perf_counter
from ..config import STT_MODEL

SAMPLE_RATE = 16000
MAX_NO_SPEECH_PROB = 0.65
MIN_AVG_LOGPROB = -1.2
MAX_COMPRESSION_RATIO = 2.4



@dataclass
class Transcription:
    text: str
    language: str
    audio_duration: float
    processing_time: float

    @property
    def rtf(self):
        if self.audio_duration == 0:
            return 0.0

        return self.processing_time / self.audio_duration

class SpeechToText:
    def __init__(
        self,
        model_id=STT_MODEL,
        language=None,
        debug=False,
    ):
        self.model_id = model_id
        self.language = language
        self.debug = debug

    def _accept_segment(self, segment):
        text = segment["text"].strip()

        if not text:
            return False

        no_speech = float(
            segment["no_speech_prob"]
        )

        avg_logprob = float(
            segment["avg_logprob"]
        )

        compression = float(
            segment["compression_ratio"]
        )

        if self.debug:
            print(
                f"Whisper: "
                f"no_speech={no_speech:.3f}, "
                f"logprob={avg_logprob:.3f}, "
                f"compression={compression:.3f}"
            )

        if not all(map(math.isfinite, (
            no_speech,
            avg_logprob,
            compression,
        ))):
            return False

        if no_speech > MAX_NO_SPEECH_PROB:
            return False

        if avg_logprob < MIN_AVG_LOGPROB:
            return False

        if compression > MAX_COMPRESSION_RATIO:
            return False

        return True

    def transcribe(self, audio):
        import mlx_whisper
        start = perf_counter()

        result = mlx_whisper.transcribe(
            audio,
            path_or_hf_repo=self.model_id,
            language=self.language,
            task="transcribe",
            temperature=0.0,
            condition_on_previous_text=False,
            word_timestamps=False,
            no_speech_threshold=0.6,
            logprob_threshold=-1.0,
            compression_ratio_threshold=2.4,
            verbose=None,
        )

        accepted = []

        for segment in result["segments"]:
            if self._accept_segment(segment):
                accepted.append(
                    segment["text"]
                )

            elif self.debug:
                print(
                    "Сомнительный сегмент отброшен: "
                    f"{segment['text'].strip()}"
                )

        elapsed = perf_counter() - start

        return Transcription(
            text="".join(accepted).strip(),
            language=result["language"],
            audio_duration=len(audio) / SAMPLE_RATE,
            processing_time=elapsed,
        )

    def recognize(self, audio, target):
        previous = self.language
        try:
            self.language = None
            result = self.transcribe(audio)
            if result.language not in {"ru", target}:
                self.language = "ru"
                result = self.transcribe(audio)
            return result if result.text and result.language in {"ru", target} else None
        finally:
            self.language = previous
