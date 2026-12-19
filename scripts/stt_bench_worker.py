"""One local model per process; blind input, no learner DB or cloud inference."""
import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import resource
import sys
import time
import wave

MODELS={
    "parakeet-v3":"mlx-community/parakeet-tdt-0.6b-v3",
    "qwen-06":"mlx-community/Qwen3-ASR-0.6B-8bit",
    "qwen-17":"mlx-community/Qwen3-ASR-1.7B-8bit",
    "whisper-large":"mlx-community/whisper-large-v3-mlx",
}

def peak_memory():
    # Darwin ru_maxrss is bytes. MLX peak is a separate allocator measure,
    # not an additive component of total process RSS.
    result={"rss_peak_bytes":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}
    try:
        import mlx.core as mx
        result["mlx_peak_bytes"]=mx.get_peak_memory()
    except Exception:pass
    return result

def write(file,row):
    file.write(json.dumps(row,ensure_ascii=False,allow_nan=False)+"\n")
    file.flush()
    os.fsync(file.fileno())

def setup(backend,voice_root,download):
    import numpy as np
    if backend.startswith("whisper"):
        from course_voice_io import enable_voice_checkout
        enable_voice_checkout(voice_root)
        from ai_tutor.inference.stt import SpeechToText
        from ai_tutor.config import STT_MODEL
        from course.short_transcript import short_english_candidate,spelling_candidate,has_pcm_variation
        model_id=MODELS.get(backend,STT_MODEL)
    else:
        model_id=MODELS[backend]
    from huggingface_hub import snapshot_download
    started=time.perf_counter()
    # Resolve exact cached snapshot; no per-utterance download or cloud call.
    path=Path(snapshot_download(model_id,local_files_only=not download))
    download_s=time.perf_counter()-started
    os.environ.update(HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1")
    started=time.perf_counter()
    if backend.startswith("whisper"):
        stt=SpeechToText(model_id=str(path))
        def decode(file,case):
            with wave.open(str(file),"rb") as w:
                audio=np.frombuffer(w.readframes(w.getnframes()),dtype="<i2").astype(np.float32)/32768.
            if backend=="whisper-current":
                if not has_pcm_variation(audio):return ""
                result=stt.recognize(audio,"en")
                if case["short_hint"]:result=short_english_candidate(stt,audio,result,lambda _,f:f())
                if case["spelling"]:result=spelling_candidate(stt,audio,result,lambda _,f:f())
            else:
                result=stt.transcribe(audio)
            return result.text if result else ""
        # Whisper loads lazily on its first decode: captured as cold latency.
    elif backend=="parakeet-v3":
        from parakeet_mlx import from_pretrained
        model=from_pretrained(str(path))
        def decode(file,case):return model.transcribe(str(file)).text
    else:
        from mlx_audio.stt import load
        model=load(str(path))
        def decode(file,case):return model.generate(str(file)).text
    versions={}
    for package in ("mlx","mlx-whisper","parakeet-mlx","mlx-audio","huggingface-hub"):
        try:versions[package]=importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:pass
    return decode,{"model_id":model_id,"snapshot":path.name,"snapshot_resolution_s":download_s,
                   "setup_s":time.perf_counter()-started,"versions":versions,**peak_memory()}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--backend",required=True,choices=["whisper-current","whisper-auto",*MODELS])
    parser.add_argument("--corpus",type=Path,required=True)
    parser.add_argument("--voice-root",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--download",action="store_true")
    a=parser.parse_args()
    root=a.corpus.resolve()
    cases=json.loads((root/"blind.json").read_text())
    with a.output.open("x",encoding="utf-8") as file:
        try:
            decode,meta=setup(a.backend,a.voice_root,a.download)
            write(file,{"kind":"engine","status":"ok","backend":a.backend,**meta})
        except Exception as exc:
            write(file,{"kind":"engine","status":"error","backend":a.backend,"error":type(exc).__name__+": "+str(exc)[:500]})
            return 1
        for i,case in enumerate(cases):
            start=time.perf_counter()
            try:
                path=(root/case["file"]).resolve()
                if not path.is_relative_to(root/"audio") or not path.is_file():raise ValueError("Unsafe audio path")
                text=decode(path,case)
                if not isinstance(text,str):raise TypeError("Expected text transcript")
                result={"status":"ok","text":text}
            except Exception as exc:
                result={"status":"error","text":"","error":type(exc).__name__+": "+str(exc)[:300]}
            write(file,{"kind":"result","id":case["id"],"cold":i==0,"seconds":time.perf_counter()-start,**result})
            if i%20==0 or i==len(cases)-1:print(f"{a.backend}: {i+1}/{len(cases)}",flush=True)
        write(file,{"kind":"end",**peak_memory()})
    return 0

if __name__=="__main__":raise SystemExit(main())
