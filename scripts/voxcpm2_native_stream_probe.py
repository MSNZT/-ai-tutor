#!/usr/bin/env python3
"""Experimental incremental VAE decode on the already-approved MLX Audio model.

No independent text splitting, new model download, library edits, audio device
or tutor integration. Observe the existing autoregressive sampler, decode
bounded latent windows, and compare the emitted samples with the actual
whole-utterance decode of the exact same latents. Do not enable live output
before this equivalence and throughput gate passes.
"""
import argparse
import hashlib
import inspect
import json
from pathlib import Path
import statistics
import subprocess
import sys
import time

from voxcpm2_benchmark import ROOT, OUT, refs, setup, save, play, render, reference_hash
from voxcpm2_optimize import install_compile
from voxcpm2_runtime_validation import install_two_refs, atomic_json, memory
from voxcpm2_whole_quality import CASES, STYLES_BY_VOICE, VOICES

APPROVED_GENERATE_SHA = "4d6c2a396f17d2b2c00c69019f515fa046ad6e8861f0af5331d4e06ff8905d12"
APPROVED_REFS = {
    "puck": "cee8dcfa1709ebc86fe1f188b9889a20ed689f09c9f69489618af95eddfaea57",
    "daniel-friendly": "76a7178ca1f366e610c11089f62af599e4530e5f007b0fcfbfd1b0a7abac088f",
}
CONTEXT_FRAMES = 32
PROFILES = {"control":0, "patch-4":4, "patch-8":8, "patch-2":2}

def digest(data):
    return hashlib.sha256(data.tobytes()).hexdigest()

class Probe:
    """Observe one complete generation, keeping the original AR state intact."""
    def __init__(self, mx, model, group):
        self.mx=mx
        self.model=model
        self.vae=model.audio_vae
        self.group=group
        self.hop=int(self.vae.decode_chunk_size)
        self.sample_original=model.feat_decoder.sample
        self.decode_original=self.vae.decode
        self.pending=[]
        self.patches=[]
        self.context=None
        self.audio=[]
        self.ready=[]
        self.full_decode_calls=0
        self.latent_match=False
        self.started=time.perf_counter()
        self.decode_s=0.
        self.verify_s=0.
        self.rate=int(model.sample_rate)
        self.full_latent_frames=None
        self.tail_size=None
        self.tail_pcm=None

    def flush(self):
        if not self.pending: return
        import numpy as np
        mx=self.mx
        began=time.perf_counter()
        fresh=mx.concatenate(self.pending,axis=1)
        n=int(fresh.shape[1])
        prefix=int(self.context.shape[1]) if self.context is not None else 0
        window=mx.concatenate([self.context,fresh],axis=1) if prefix else fresh
        result=self.decode_original(window)
        mx.eval(result)
        # Conv-transpose padding can leave a fixed terminal excess. The
        # installed model returned N*hop+8 for both 4- and 8-patch windows.
        # Those samples are NOT extra speech at every internal boundary.
        pcm=np.asarray(result,dtype=np.float32).reshape(-1)
        core=(prefix+n)*self.hop
        excess=len(pcm)-core
        if excess not in (0,8) or (self.tail_size is not None and excess!=self.tail_size):
            raise RuntimeError(f"Unexpected VAE tail: {excess} (previous {self.tail_size})")
        self.tail_size=excess
        # Retain exactly one terminal candidate, from the latest window.
        self.tail_pcm=pcm[core:].copy()
        if not np.isfinite(self.tail_pcm).all():
            raise ValueError("Invalid terminal PCM")
        emitted=pcm[prefix*self.hop:core].copy()
        if not len(emitted) or not np.isfinite(emitted).all():
            raise ValueError("Invalid emitted PCM")
        self.context=window[:,-CONTEXT_FRAMES:,:]
        mx.eval(self.context)
        self.pending.clear()
        mx.synchronize()
        self.decode_s+=time.perf_counter()-began
        self.audio.append(emitted)
        self.ready.append({"ready_s":time.perf_counter()-self.started,
                           "frames":len(emitted),"context_latents":prefix})

    def sample(self,*args,**kwargs):
        value=self.sample_original(*args,**kwargs)
        # Installed generate() transposes this exact B,D,P result to B,P,D
        # and collects it; no continuation or warmup patches in approved path.
        if value.ndim!=3 or value.shape[0]!=1 or value.shape[1]!=self.model.feat_dim or value.shape[2]!=self.model.patch_size:
            raise RuntimeError(f"Unexpected sampler shape {value.shape}")
        patch=value.transpose(0,2,1)
        self.patches.append(patch)
        self.pending.append(patch)
        if len(self.pending)>=self.group:
            self.flush()
        return value

    def full_decode(self,z,*args,**kwargs):
        # Called by the ORIGINAL generator after its stop head terminates.
        # Flush final partial group BEFORE validation/full-decode overhead.
        import numpy as np
        self.full_decode_calls+=1
        self.flush()
        # Even when the patch count is an exact multiple of the group size,
        # the latest window still holds the terminal samples. Emit once,
        # only when the original stop head has ended the utterance.
        if self.tail_pcm is not None and len(self.tail_pcm):
            self.audio.append(self.tail_pcm)
            self.ready.append({"ready_s":time.perf_counter()-self.started,
                               "frames":len(self.tail_pcm),"terminal_tail":True})
        self.tail_pcm=None
        start=time.perf_counter()
        actual=np.asarray(z.astype(self.mx.float32))
        observed=np.asarray(self.mx.concatenate(self.patches,axis=1).astype(self.mx.float32))
        self.latent_match=actual.shape==observed.shape and np.array_equal(actual,observed)
        self.full_latent_frames=int(z.shape[1])
        self.verify_s+=time.perf_counter()-start
        if not self.latent_match:
            raise RuntimeError("Observed latents differ from whole decoder input; no safe streaming")
        return self.decode_original(z,*args,**kwargs)

    def attach(self):
        object.__setattr__(self.model.feat_decoder,"sample",self.sample)
        object.__setattr__(self.vae,"decode",self.full_decode)

    def detach(self):
        object.__setattr__(self.model.feat_decoder,"sample",self.sample_original)
        object.__setattr__(self.vae,"decode",self.decode_original)

    def compare(self, full):
        import numpy as np
        if self.full_decode_calls!=1 or not self.latent_match or self.pending:
            raise RuntimeError("Expected one verified full decode and complete tail")
        emitted=np.concatenate(self.audio)
        if len(emitted)!=len(full):
            raise RuntimeError(f"Tail/sample count mismatch: {len(emitted)} vs {len(full)}")
        delta=emitted.astype(np.float64)-full.astype(np.float64)
        rms=float(np.sqrt(np.mean(delta**2)))
        max_delta=float(np.max(np.abs(delta)))
        signal=float(np.sqrt(np.mean(full.astype(np.float64)**2)))
        snr=20*np.log10(signal/max(rms,1e-15)) if signal else None
        edges=np.cumsum([len(x) for x in self.audio])[:-1]
        radius=round(self.rate*.015)
        boundary=max((float(np.max(np.abs(delta[max(0,e-radius):min(len(delta),e+radius)])))
                      for e in edges),default=0.)
        tail=float(np.max(np.abs(delta[-min(len(delta),round(self.rate*.25)):])))
        # Mathematical equivalence is judged by actual values, not just length.
        # A nonzero tolerance is a provisional numerical gate, not listening approval.
        numerical_ok=bool(max_delta<=.001 and snr is not None and snr>=50)
        until=0.; gaps=0.
        for r in self.ready:
            t=r["ready_s"]
            if until: gaps+=max(0.,t-until)
            until=max(until,t)+r["frames"]/self.rate
        return emitted,{"latent_match":self.latent_match,"latent_frames":self.full_latent_frames,
                        "patches":len(self.patches),"chunks":len(self.audio),
                        "sample_count_match":True,"terminal_excess_samples":self.tail_size,
                        "exact_pcm":bool(np.array_equal(emitted,full)),
                        "max_abs_delta":max_delta,"rmse":rms,"snr_db":float(snr) if snr is not None else None,
                        "boundary_max_delta":boundary,"tail_max_delta":tail,"numerical_ok":numerical_ok,
                        "first_ready_s":self.ready[0]["ready_s"],"last_ready_s":self.ready[-1]["ready_s"],
                        "stream_rtf":self.ready[-1]["ready_s"]/(len(full)/self.rate),
                        "estimated_gap_s":gaps,"window_decode_s":self.decode_s,
                        "latent_verification_s":self.verify_s,"schedule":self.ready}

def worker(a):
    import numpy as np
    name=a.profile
    group=PROFILES[name]
    directory=a.output/name
    refs_map={"puck":a.puck,"daniel-friendly":a.daniel}
    stats={"encoder_calls":0,"hits":0,"misses":0,"encode_s":0.,"compiled_calls":0}
    report={"profile":name,"group_patches":group,"context_frames":CONTEXT_FRAMES,
            "status":"loading","rows":[],"stats":stats,"steps":7,"cfg":2.0,"seed":42,
            "voices":{v:{"reference":str(p),"sha256":reference_hash(p),
                         "instruction":STYLES_BY_VOICE[v]} for v,p in refs_map.items()}}
    def checkpoint(): atomic_json(directory/"metrics.json",report)
    checkpoint()
    try:
        mx,model,meta=setup("4bit")
        report["metadata"]=meta
        source_hash=hashlib.sha256(inspect.getsource(model.generate).encode()).hexdigest()
        report["generate_source_sha256"]=source_hash
        if source_hash!=APPROVED_GENERATE_SHA:
            raise RuntimeError("Installed generate() differs from the approved version; inspect implementation before probing")
        if getattr(model.audio_vae.config,"use_noise_block",None) is not False:
            raise RuntimeError("VAE has noise or unknown config; extra decodes may affect RNG")
        for v,p in refs_map.items():
            if reference_hash(p)!=APPROVED_REFS[v]:
                raise RuntimeError(f"{v}: reference changed since quality approval")
        install_two_refs(mx,model,refs_map,stats)
        report["compile_status"]=install_compile(mx,model,stats)
        report["status"]="warming"
        checkpoint()
        for v in VOICES:
            render(mx,model,"Hello, let's begin.",7,ref=refs_map[v],instruct=STYLES_BY_VOICE[v])
        if not stats["compiled_calls"]: raise RuntimeError("Compiled estimator not exercised")
        if group:
            probe=Probe(mx,model,group)
            probe.attach()
            try:
                full,_,_=render(mx,model,"Hello, let's begin.",7,ref=refs_map["puck"])
                _,report["warmup_probe"]=probe.compare(full)
            finally: probe.detach()
        if hasattr(mx,"reset_peak_memory"): mx.reset_peak_memory()
        report["status"]="running"
        checkpoint()
        for label in a.labels:
            for v in VOICES:
                print(name,v,label,flush=True)
                probe=Probe(mx,model,group) if group else None
                if probe: probe.attach()
                try:
                    full,rate,row=render(mx,model,CASES[label],7,ref=refs_map[v],instruct=STYLES_BY_VOICE[v])
                finally:
                    if probe: probe.detach()
                row.update(voice=v,label=label,text=CASES[label],full_sha256=digest(full),
                           memory=memory(mx))
                if probe:
                    if rate!=probe.rate: raise RuntimeError("Sample rate mismatch")
                    emitted,metrics=probe.compare(full)
                    row["stream"]=metrics
                    save(directory/v/(label+"-stream.wav"),emitted,rate)
                save(directory/v/(label+"-full.wav"),full,rate)
                report["rows"].append(row)
                checkpoint()
                print(f"  full incl. probe={row['generation_s']:.3f}s",row.get("stream",{}).get("first_ready_s"),flush=True)
        if stats["misses"]!=2 or not stats["hits"]: raise RuntimeError("Reference cache not isolated")
        report["status"]="ok"
        if group and not all(r["stream"]["numerical_ok"] for r in report["rows"]):
            report["status"]="numerical_mismatch"
    except Exception as exc:
        import traceback
        traceback.print_exc()
        report.update(status="error",error=str(exc))
    finally: checkpoint()
    return int(report["status"]!="ok")

def summarize(base,outcomes):
    reports={}
    for name in outcomes:
        p=base/name/"metrics.json"
        if p.is_file(): reports[name]=json.loads(p.read_text())
    control={(r["voice"],r["label"]):r for r in reports.get("control",{}).get("rows",[])}
    result={}
    for name,status in outcomes.items():
        rows=reports.get(name,{}).get("rows",[])
        streams=[r["stream"] for r in rows if "stream" in r]
        matched=sum(r["full_sha256"]==control[(r["voice"],r["label"])]["full_sha256"]
                    for r in rows if (r["voice"],r["label"]) in control)
        item={"status":status,"turns":len(rows),"full_pcm_matches_control":matched,
              "control_pairs":sum((r["voice"],r["label"]) in control for r in rows),
              "numerical_passes":sum(s["numerical_ok"] for s in streams),
              "exact_stream_pcm":sum(s["exact_pcm"] for s in streams),
              "median_control_rtf":statistics.median(r["rtf"] for r in rows) if rows else None,
              "peak_mlx_bytes":max((r["mlx_peak_bytes"] for r in rows),default=None)}
        for key in ("first_ready_s","last_ready_s","stream_rtf","estimated_gap_s","max_abs_delta","tail_max_delta"):
            vals=[s[key] for s in streams]
            if vals: item[key]={"median":statistics.median(vals),"max":max(vals)}
        if name!="control" and status=="ok" and (not rows or matched!=len(rows)):
            item["status"]="ar_output_changed"
        result[name]=item
        print(name,item,flush=True)
    atomic_json(base/"summary.json",result)
    return result

def self_test():
    """Exercise sample observation, causal overlap, final partial group and guard."""
    import numpy as np
    class FakeMX:
        float32=np.float32
        concatenate=staticmethod(np.concatenate)
        @staticmethod
        def eval(*args): pass
        @staticmethod
        def synchronize(): pass
    class FakeVAE:
        decode_chunk_size=3
        tail_size=0
        def decode(self,z):
            x=z[:,:,0]
            prev=np.pad(x,((0,0),(2,0)))[:,:x.shape[1]]
            pcm=(x+prev*.25).astype(np.float32)
            # Distinct terminal values ensure duplicated/dropped tail fails.
            return np.concatenate([np.repeat(pcm,3,axis=1),
                                   np.repeat(x[:,-1:],self.tail_size,axis=1)],axis=1)
    class FakeSampler:
        def __init__(self): self.i=0
        def sample(self):
            self.i+=1
            return np.full((1,1,2),self.i*.01,dtype=np.float32)
    class FakeModel:
        feat_dim=1
        patch_size=2
        sample_rate=48000
        def __init__(self):
            self.audio_vae=FakeVAE()
            self.feat_decoder=FakeSampler()
    for tail in (0,8):
        for group in (4,8):
            for patches in (1,group,20,21,24,25):
                model=FakeModel()
                model.audio_vae.tail_size=tail
                probe=Probe(FakeMX,model,group)
                probe.attach()
                try:
                    latents=[model.feat_decoder.sample().transpose(0,2,1) for _ in range(patches)]
                    full=model.audio_vae.decode(np.concatenate(latents,axis=1)).reshape(-1)
                    audio,row=probe.compare(full)
                    assert np.array_equal(audio,full)
                    assert row["exact_pcm"] and row["latent_match"]
                    assert row["chunks"]==(patches+group-1)//group+bool(tail)
                    assert row["terminal_excess_samples"]==tail
                    assert len(audio)==patches*2*3+tail
                    if tail:
                        assert row["schedule"][-1]["terminal_tail"]
                        assert row["schedule"][-1]["frames"]==tail
                finally:
                    probe.detach()
    model=FakeModel()
    model.audio_vae.tail_size=7
    probe=Probe(FakeMX,model,4)
    probe.attach()
    try:
        try:
            for _ in range(4): model.feat_decoder.sample()
        except RuntimeError as exc:
            assert "Unexpected VAE tail" in str(exc)
        else:
            raise AssertionError("Unexpected tail must fail closed")
    finally: probe.detach()
    model=FakeModel()
    probe=Probe(FakeMX,model,4)
    probe.attach()
    try:
        latent=model.feat_decoder.sample().transpose(0,2,1)
        try:
            model.audio_vae.decode(latent+1)
        except RuntimeError as exc:
            assert "latents differ" in str(exc)
        else:
            raise AssertionError("Mismatched latents must fail closed")
    finally: probe.detach()
    print("24 causal overlap/tail cases, unexpected length and latent mismatch checks passed.")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--self-test",action="store_true")
    p.add_argument("--profiles",nargs="+",choices=PROFILES,default=["control","patch-4","patch-8"])
    p.add_argument("--profile",choices=PROFILES,default="control")
    p.add_argument("--labels",nargs="+",choices=CASES,default=["short-ru","short-en","short-mixed","03-mixed","ending"])
    p.add_argument("--daniel",type=Path)
    p.add_argument("--puck",type=Path,default=Path.home()/"ai-tutor-validation/voices/puck.wav")
    p.add_argument("--output",type=Path,default=OUT/"native-stream-probe-v2")
    p.add_argument("--play-only",action="store_true")
    p.add_argument("--worker",action="store_true",help=argparse.SUPPRESS)
    a=p.parse_args()
    if a.self_test: self_test();return 0
    a.output=a.output.expanduser().resolve()
    if a.output.is_relative_to(ROOT): p.error("Output must be outside repository")
    if a.play_only:
        runs=sorted(x for x in a.output.glob("*") if x.is_dir() and (x/"summary.json").is_file())
        if not runs: p.error("No completed run")
        base=runs[-1]
        for label in a.labels:
            for v in VOICES:
                for name in a.profiles:
                    path=base/name/v/(label+("-full.wav" if name=="control" else "-stream.wav"))
                    if path.is_file():
                        print(name,v,label,flush=True);play(path);time.sleep(.4)
        return 0
    a.daniel=a.daniel or refs(ROOT).get("daniel")
    if not a.daniel: p.error("Daniel reference missing")
    a.daniel=a.daniel.expanduser().resolve()
    a.puck=a.puck.expanduser().resolve()
    if not a.daniel.is_file() or not a.puck.is_file(): p.error("Both reference WAVs must exist")
    if a.worker: return worker(a)
    if "control" not in a.profiles: p.error("Control is required for waveform comparison")
    base=a.output/time.strftime("%Y%m%d-%H%M%S")
    base.mkdir(parents=True,exist_ok=False)
    outcomes={}
    for name in dict.fromkeys(a.profiles):
        cmd=[sys.executable,"-u",str(Path(__file__).resolve()),"--worker","--profile",name,
             "--output",str(base),"--daniel",str(a.daniel),"--puck",str(a.puck),"--labels",*a.labels]
        try:
            proc=subprocess.run(cmd,timeout=420)
            path=base/name/"metrics.json"
            outcomes[name]=json.loads(path.read_text()).get("status","incomplete") if path.is_file() else f"exit_{proc.returncode}"
            if proc.returncode and outcomes[name]=="ok": outcomes[name]=f"exit_{proc.returncode}"
        except subprocess.TimeoutExpired:
            outcomes[name]="timeout"
        atomic_json(base/"outcomes.json",outcomes)
    result=summarize(base,outcomes)
    print("Saved:",base,flush=True)
    return int(any(r["status"]!="ok" for r in result.values()))
if __name__=="__main__":
    raise SystemExit(main())
