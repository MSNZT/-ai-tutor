"""Private, on-demand audio for a deliberately bounded formative practice pool.

No WAV files, no cloud, no diagnostic scripts. The injected local renderer
must synthesize the exact English text; technical waveform checks do not
establish pronunciation, clarity or independent assessment validity.
"""
from pathlib import Path
from copy import deepcopy
import hashlib
import io
import math
import struct
import wave
if __package__:
    from .audio_assets import recording_queue,canonical
else:
    from audio_assets import recording_queue,canonical

# Only simple single-speaker semantic listening recipes. Other directions
# (letter/number spacing, minimal pairs, speaker identity, accent, prosody)
# need their own validated rendering contracts before they are admitted.
RECIPES={
    "task.en.a0.listening.02.o01.audio.1":("Hi there!","Дружелюбное приветствие."),
    "task.en.a0.listening.02.o01.audio.2":("See you later!","Дружелюбное завершение."),
    "task.en.a0.listening.02.o02.audio.1":("Where are you from?","Медленно, без неестественного разделения слов."),
    "task.en.a0.listening.02.o02.audio.2":("What's your name?","Ясно, естественное сокращение."),
    "task.en.a0.listening.02.o03.audio.1":("Open your book, please.","Ясно и медленно."),
    "task.en.a0.listening.02.o03.audio.2":("Stand up, please.","Ясно."),
}
RENDERER_ID="supertonic-3/M1/en/speed-0.95/steps-10/v1"

def wave_duration(raw):
    if not isinstance(raw,bytes) or not raw or len(raw)>12_000_000:
        raise ValueError("Invalid synthesized WAV")
    try:
        with wave.open(io.BytesIO(raw),"rb") as wav:
            rate,n=wav.getframerate(),wav.getnframes()
            if (wav.getnchannels()!=1 or wav.getsampwidth()!=2 or wav.getcomptype()!="NONE"
                    or not 16000<=rate<=48000 or not 0.1<=n/rate<=60):
                raise ValueError("Invalid synthesized PCM")
            frames=wav.readframes(n)
            if len(frames)!=n*2:
                raise ValueError("Truncated synthesized WAV")
    except (wave.Error,EOFError) as exc:
        raise ValueError("Invalid synthesized WAV") from exc
    peak=energy=clipped=0
    for (sample,) in struct.iter_unpack("<h",frames):
        peak=max(peak,abs(sample))
        energy+=sample*sample
        clipped+=abs(sample)>=32767
    if peak<64 or math.sqrt(energy/n)<8 or clipped/n>.001:
        raise ValueError("Silent or clipped synthesized WAV")
    return n/rate

class SynthesizedPracticeAudio:
    """Trusted local practice adapter; never accepted by diagnostic stores."""
    def __init__(self,root,render):
        if not callable(render):
            raise ValueError("Local renderer required")
        self.root=Path(root).resolve()
        self.manifest_hash=hashlib.sha256((self.root/"manifest.json").read_bytes()).hexdigest()
        self._render=render
        self._jobs={}
        for job in recording_queue(self.root)["jobs"]:
            task=job["task_id"]
            if task not in RECIPES or job["source_kind"]!="audio_unit":
                continue
            parts=job["segments"]
            if len(parts)!=1 or parts[0]["speaker"]!="A" or (parts[0]["text"],parts[0]["direction"])!=RECIPES[task]:
                raise ValueError("Synthesis recipe requires explicit review")
            self._jobs[job["clip_id"]]=deepcopy(job)
        if {j["task_id"] for j in self._jobs.values()}!=set(RECIPES):
            raise ValueError("Missing synthesis recipe")

    def available(self,clip_id,task_id):
        job=self._jobs.get(clip_id)
        return bool(job and job["task_id"]==task_id)

    def script_hash(self,clip_id,task_id):
        if not self.available(clip_id,task_id):
            raise ValueError("Synthesized practice script unavailable")
        return hashlib.sha256(canonical([RENDERER_ID,self._jobs[clip_id]["script_sha256"]])).hexdigest()

    def load(self,clip_id,task_id):
        script_hash=self.script_hash(clip_id,task_id)
        raw=self._render(self._jobs[clip_id]["segments"][0]["text"])
        return {"wav":raw,"duration_s":wave_duration(raw),
                "asset_sha256":hashlib.sha256(raw).hexdigest(),
                "script_sha256":script_hash}
