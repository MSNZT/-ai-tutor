"""Optional local Parakeet ASR, using the same API as the human benchmark."""
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from .stt import Transcription,SAMPLE_RATE
from .transcript_quality import valid_transcript

MODEL='mlx-community/parakeet-tdt-0.6b-v3'


class ParakeetSTT:
    supports_auto_accept=False

    def __init__(self, *, factory=None):
        if factory is None:
            try:
                from parakeet_mlx import from_pretrained
            except ImportError as exc:
                raise RuntimeError('Установи Parakeet: uv add parakeet-mlx==0.8.0') from exc
            factory=from_pretrained
        self.model=factory(MODEL)

    def recognize(self,audio,target):
        import numpy as np
        from ..audio.processing import save_wav,pcm16
        audio=np.asarray(audio,dtype=np.float32)
        if audio.ndim!=1 or not 0<len(audio)<=SAMPLE_RATE*20 or not np.isfinite(audio).all():
            return None
        # Reject numerical silence. Do not normalize quiet recordings:
        # amplification of noise would not establish actual speech.
        if float(np.max(np.abs(audio)))<1e-5:
            return None
        start=perf_counter()
        # The verified high-level API accepts a path. Use a private temporary
        # directory; no recording is retained in project data or sent online.
        with TemporaryDirectory(prefix='ai-tutor-asr-') as tmp:
            path=Path(tmp)/'speech.wav'
            save_wav(path,pcm16(audio),SAMPLE_RATE)
            result=self.model.transcribe(str(path))
        text=result.text.strip()
        if not valid_transcript(text):
            return None
        # Language and confidence were not validated in our benchmark.
        # Never invent them from script, and never auto-submit this result.
        return Transcription(text,'und',len(audio)/SAMPLE_RATE,perf_counter()-start,
                             auto_acceptable=False,diagnostics={'backend':'parakeet','confidence_calibrated':False})
