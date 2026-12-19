"""Short native worker parity check using the already completed policy audit.

No new dataset/model download, no learner DB, no TTS/LLM API, no raw
transcripts in the console output. Prior hypotheses are used only for the
post-decode comparison, never supplied to the ASR process.
"""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sys
import time
import unicodedata
import wave

from course_qwen_runtime import QwenSTT, REVISION, VERSIONS, RATE, MAX_SECONDS

DEFAULT_ROOT=Path.home()/"ai-tutor-validation"/"stt-qwen-policy-v1"
SLICES=("short_isolated_en","short_natural_en","mixed_read_nc",
        "long_en","long_ru","noise_control")

def read_json(path):
    return json.loads(path.read_bytes())

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def words(text):
    return re.findall(r"[^\W_]+(?:'[^\W_]+)*",
                      unicodedata.normalize("NFKC",text).casefold().replace("’","'"),
                      re.UNICODE)

def select_cases(root):
    # Verify identity of the completed audit; select by slice and prior
    # availability, not by whether the old hypothesis matched a reference.
    raw=(root/"blind.json").read_bytes()
    fingerprint=read_json(root/"header.json")["fingerprint"]
    if (fingerprint["queue_sha256"]!=sha(raw) or fingerprint["revision"]!=REVISION
            or fingerprint["runtime"]!=VERSIONS):
        raise ValueError("Frozen audit identity/revision does not match")
    blind=json.loads(raw)
    if read_json(root/"complete.json")["count"]!=len(blind):
        raise ValueError("Policy audit is incomplete")
    byid={r["id"]:r for r in blind}
    refs=read_json(root/"references.json")
    if len(byid)!=len(blind) or len({r["id"] for r in refs})!=len(refs) or set(byid)!={r["id"] for r in refs}:
        raise ValueError("Frozen audit manifest mismatch")
    sources=read_json(root/"sources.json")
    cases=[]
    for label in SLICES:
        eligible=[]
        for ref in refs:
            if ref["slice"]!=label:
                continue
            rid=ref["id"]
            if not isinstance(rid,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}",rid):
                raise ValueError("Invalid frozen audit ID")
            item=byid[rid]
            if any(ref[k]!=item[k] for k in ("panel","file","sha256")):
                raise ValueError("Frozen audio reference mismatch")
            prior=read_json(root/"runs"/(rid+".json"))
            if prior["id"]!=rid:
                raise ValueError("Frozen run ID mismatch")
            neutral=prior["attempts"]["neutral"]
            if neutral["error"] is not None or not isinstance(neutral["text"],str):
                continue
            # One blank-noise control and nonempty speech probes. The
            # neutral hypothesis is a parity baseline, not a correct answer.
            if bool(words(neutral["text"]))==(label=="noise_control"):
                continue
            if label=="noise_control" and prior["signal"]["constant"]:
                continue
            eligible.append((item,neutral["text"],float(ref["seconds"])))
        if not eligible:
            raise ValueError("Missing prior usable neutral probe: "+label)
        # Exercise the long-generation ceiling on the longest two probes;
        # keep the short and mixed checks deterministic by frozen ID.
        eligible.sort(key=lambda r:(-r[2] if label.startswith("long_") else 0,r[0]["id"]))
        item,prior,_=eligible[0]
        source=Path(sources[item["panel"]]["root"]).resolve()
        path=(source/item["file"]).resolve()
        if not path.is_relative_to((source/"audio").resolve()):
            raise ValueError("Audio path outside frozen source")
        cases.append((label,item["id"],path,item["sha256"],prior))
    return cases

def read_audio(path,digest):
    import numpy as np
    if path.suffix==".npy":
        data=path.read_bytes()
        if sha(data)!=digest:raise ValueError("Frozen NPY hash mismatch")
        x=np.load(io.BytesIO(data),allow_pickle=False)
        if x.ndim!=1 or x.dtype!=np.float32:
            raise ValueError("Expected float32 mono NPY")
    else:
        with wave.open(str(path),"rb") as wav:
            if (wav.getnchannels(),wav.getsampwidth(),wav.getframerate())!=(1,2,RATE):
                raise ValueError("Expected mono PCM16 16 kHz WAV")
            data=wav.readframes(wav.getnframes())
        if sha(data)!=digest:raise ValueError("Frozen PCM hash mismatch")
        x=np.frombuffer(data,dtype="<i2").astype(np.float32)/32768.
    if not 0<len(x)<=RATE*MAX_SECONDS or not np.isfinite(x).all():
        raise ValueError("Invalid frozen audio")
    return x

def run(root,backend,emit=print):
    cases=select_cases(root)
    # Validate selected files before allocating the model.
    inputs=[(label,rid,read_audio(path,digest),prior)
            for label,rid,path,digest,prior in cases]
    matches=0
    try:
        start=time.perf_counter()
        ready=backend.start()
        pid=backend.proc.pid
        emit(json.dumps({"event":"ready","revision":ready["revision"],
                         "versions":ready["versions"],"load_ms":round((time.perf_counter()-start)*1000)}))
        for label,rid,audio,prior in inputs:
            start=time.perf_counter()
            got=backend.recognize(audio,"en")
            text=got.text if got else ""
            matched=words(text)==words(prior)
            matches+=matched
            if backend.proc is None or backend.proc.pid!=pid:
                raise RuntimeError("Qwen process changed unexpectedly")
            emit(json.dumps({"event":"probe","slice":label,"id":rid,
                             "audio_s":round(len(audio)/RATE,2),
                             "ms":round((time.perf_counter()-start)*1000),
                             "neutral_parity":matched,"empty":not bool(words(text))}))
    finally:
        backend.close()
    emit(json.dumps({"event":"complete","parity":matches,"total":len(cases),
                     "worker_closed":backend.proc is None}))
    return 0 if matches==len(cases) and backend.proc is None else 1

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,default=Path(os.environ.get("STT_QWEN_POLICY_ROOT",str(DEFAULT_ROOT))))
    a=p.parse_args()
    try:
        return run(a.root,QwenSTT())
    except Exception as exc:
        # No raw audio, hypotheses, secrets or private transcript printed.
        print("Native Qwen smoke failed:",type(exc).__name__,str(exc)[:160],file=sys.stderr)
        return 2

if __name__=="__main__":
    raise SystemExit(main())
