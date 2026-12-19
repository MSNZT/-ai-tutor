#!/usr/bin/env python3
"""Persistent local VoxCPM2 worker in the validated MLX Audio environment.

stdout is a framed binary protocol; logs go to stderr. One model, one
inference thread, whole utterances. No mic, network provider or learner DB.
Initially retain the full-decode oracle, exactly as in the validated probe.
"""
import argparse
from contextlib import redirect_stdout
import hashlib
import inspect
import json
import os
from pathlib import Path
import sys
import time

MAX_TEXT=4000
MAX_SECONDS=180

def send(out,message,pcm=None):
    if pcm is not None:
        message=dict(message,bytes=len(pcm))
    out.write(json.dumps(message,ensure_ascii=True,separators=(",",":"),allow_nan=False).encode()+b"\n")
    if pcm is not None:out.write(pcm)
    out.flush()

def run(a,out):
    import numpy as np
    from voxcpm2_benchmark import setup,render,reference_hash
    from voxcpm2_native_stream_probe import Probe,APPROVED_GENERATE_SHA,APPROVED_REFS
    from voxcpm2_whole_quality import STYLES_BY_VOICE
    from voxcpm2_runtime_validation import install_two_refs,memory
    from voxcpm2_optimize import install_compile
    refs={"daniel-friendly":a.daniel,"puck":a.puck}
    for v,p in refs.items():
        if not p.is_file() or reference_hash(p)!=APPROVED_REFS[v]:
            raise RuntimeError(f"Unapproved reference: {v}")
    mx,model,meta=setup("4bit")
    if (meta["mlx_audio"]!="0.6.10" or meta["mlx"]!="0.32.5" or
        hashlib.sha256(inspect.getsource(model.generate).encode()).hexdigest()!=APPROVED_GENERATE_SHA):
        raise RuntimeError("Validated MLX/MLX Audio implementation required")
    if getattr(model.audio_vae.config,"use_noise_block",None) is not False:
        raise RuntimeError("Unexpected stochastic VAE")
    stats={"encoder_calls":0,"hits":0,"misses":0,"encode_s":0.,"compiled_calls":0}
    install_two_refs(mx,model,refs,stats)
    install_compile(mx,model,stats)

    class StreamingProbe(Probe):
        def __init__(self,rid,emit):
            super().__init__(mx,model,4)
            self.rid=rid
            self.emit=emit
            self.sent=0
            self.frames=0
        def dispatch(self):
            while self.sent<len(self.audio):
                x=self.audio[self.sent]
                self.frames+=len(x)
                if self.frames>self.rate*MAX_SECONDS:
                    raise RuntimeError("Speech exceeds duration limit")
                if self.emit:
                    send(out,{"event":"pcm","id":self.rid,"rate":self.rate,
                              "frames":len(x)},np.asarray(x,dtype="<f4").tobytes())
                self.sent+=1
        def flush(self):
            super().flush()
            self.dispatch()
        def full_decode(self,z,*args,**kwargs):
            result=super().full_decode(z,*args,**kwargs)
            self.dispatch()
            return result

    def turn(text,voice,rid,emit):
        probe=StreamingProbe(rid,emit)
        probe.attach()
        try:
            full,rate,row=render(mx,model,text,7,ref=refs[voice],instruct=STYLES_BY_VOICE[voice])
        finally:
            probe.detach()
        emitted,stream=probe.compare(full)
        if rate!=probe.rate or len(emitted)!=probe.frames or not stream["numerical_ok"]:
            raise RuntimeError("Streaming oracle mismatch")
        if not np.isfinite(emitted).all() or np.max(np.abs(emitted))<1e-5:
            raise RuntimeError("Invalid synthesized speech")
        return {"event":"done","id":rid,"frames":probe.frames,"rate":rate,
                "generation_s":row["generation_s"],"first_ready_s":stream["first_ready_s"],
                "stream_rtf":stream["stream_rtf"],"max_abs_delta":stream["max_abs_delta"],
                "tail_max_delta":stream["tail_max_delta"],"memory":memory(mx),
                "cache_hits":stats["hits"],"cache_misses":stats["misses"]}

    for voice in refs:
        turn("Hello, let's begin.",voice,0,False)
    if stats["misses"]!=2 or not stats["compiled_calls"]:
        raise RuntimeError("Reference cache/compilation not verified")
    send(out,{"event":"ready","pid":os.getpid(),"model":meta,"memory":memory(mx)})
    last=0
    while True:
        line=sys.stdin.buffer.readline(65537)
        if not line:return 0
        rid=None
        try:
            if len(line)>65536 or not line.endswith(b"\n"):raise ValueError("Oversized command")
            req=json.loads(line)
            if req=={"action":"close"}:return 0
            if (not isinstance(req,dict) or set(req)!={"action","id","voice","text"}
                or req["action"]!="speak" or type(req["id"]) is not int or req["id"]<=last
                or req["voice"] not in refs or not isinstance(req["text"],str)
                or not 1<=len(req["text"])<=MAX_TEXT or "\x00" in req["text"]
                or not any(c.isalnum() for c in req["text"])):
                raise ValueError("Invalid synthesis command")
            rid=last=req["id"]
            send(out,turn(req["text"],req["voice"],rid,True))
        except Exception as exc:
            # Treat any generation/protocol failure as fatal; no partially
            # mutated model is reused. Do not log learner/lesson text.
            send(out,{"event":"error","id":rid,"error":type(exc).__name__})
            return 1

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--daniel",type=Path,required=True)
    p.add_argument("--puck",type=Path,required=True)
    a=p.parse_args()
    os.environ["HF_HUB_OFFLINE"]="1"
    os.environ["TRANSFORMERS_OFFLINE"]="1"
    out=sys.stdout.buffer
    with redirect_stdout(sys.stderr):
        try:return run(a,out)
        except Exception as exc:
            print("Vox worker startup:",type(exc).__name__,str(exc),file=sys.stderr,flush=True)
            send(out,{"event":"error","id":None,"error":type(exc).__name__})
            return 1

if __name__=="__main__":
    raise SystemExit(main())
