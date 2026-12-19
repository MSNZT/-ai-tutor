"""Independent macOS learner TTS, deterministic acoustic damage and WAV I/O.

The tutor never receives the intended text, only real PCM or microphone audio.
No downloads or cloud TTS. Synthetic perturbations are NOT real foreign accents.
"""
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import time
import wave
import numpy as np
from voice_beta_journal import sync_bytes,wav_bytes

RATE=16000
CONDITIONS=("clean","quiet","noise10","noise0","clipping","dropout","pause","fast","slow","silence","noise_only","far")

def decode(path):
    with wave.open(str(path),"rb") as w:
        if (w.getnchannels(),w.getsampwidth(),w.getframerate(),w.getcomptype())!=(1,2,RATE,"NONE"):
            raise ValueError("Expected uncompressed mono 16kHz PCM16")
        return w.readframes(w.getnframes())

def quantize(samples):
    return np.round(np.clip(samples,-1,32767/32768)*32768).astype("<i2").tobytes()

def samples(pcm):
    return np.frombuffer(pcm,dtype="<i2").astype(np.float32)/32768.

def transform(pcm,condition,seed):
    if condition not in CONDITIONS:raise ValueError("Unknown audio condition")
    x=samples(pcm).copy()
    if not len(x):raise ValueError("Empty source")
    rng=np.random.default_rng(seed)
    peak=max(float(np.max(np.abs(x))),1e-6)
    x=x*(.65/peak)
    if condition=="quiet":
        x*=.035
    elif condition in ("noise10","noise0","noise_only"):
        rms=max(float(np.sqrt(np.mean(x*x))),.01)
        noise=rng.normal(0,1,len(x)).astype(np.float32)
        scale=rms/(10**((10 if condition=="noise10" else 0)/20))
        x=noise*scale if condition=="noise_only" else x+noise*scale
    elif condition=="clipping":
        x=np.clip(x*5,-.5,.5)
    elif condition=="dropout":
        start=len(x)//3
        x[start:start+min(RATE//5,len(x)//4)]=0
    elif condition=="pause":
        mid=len(x)//2
        # Insert a pause without deleting speech; intentionally may interrupt
        # a phoneme, stressing segmentation rather than natural prosody.
        x=np.concatenate((x[:mid],np.zeros(int(RATE*1.6),dtype=np.float32),x[mid:]))
    elif condition=="silence":
        x=np.zeros(RATE*2,dtype=np.float32)
    elif condition=="far":
        # Simple attenuation and delayed echo, NOT a calibrated room model.
        delay=int(.085*RATE)
        echo=np.zeros(len(x)+delay,dtype=np.float32)
        echo[:len(x)]=x*.12
        echo[delay:]+=x*.055
        x=echo
    # Deliberate leading/trailing room for native capture and VAD.
    return quantize(np.concatenate((np.zeros(RATE//5),x,np.zeros(RATE//3))))

def metrics(pcm):
    x=samples(pcm)
    return {"seconds":round(len(x)/RATE,4),"peak":round(float(np.max(np.abs(x))),6),
            "rms":round(float(np.sqrt(np.mean(x*x))),6)}

class MacStudentVoice:
    def __init__(self,cache,run,english=None,russian=None):
        self.cache=Path(cache)
        self.cache.mkdir(exist_ok=True)
        self.run=run
        for cmd in ("say","afconvert","afplay"):
            if not shutil.which(cmd):raise RuntimeError("macOS "+cmd+" unavailable")
        result=self.run(["say","-v","?"],capture=True,timeout=20)
        listing=result.decode("utf-8",errors="replace")
        choices=[]
        for line in listing.splitlines():
            match=re.match(r"^(.+?)\s+([a-z]{2}_[A-Z]{2})\s+#",line)
            if match:choices.append((match[1].strip(),match[2]))
        def select(lang,requested,preferred):
            names=[name for name,locale in choices if locale.startswith(lang+"_")]
            if requested:
                if requested not in names:raise ValueError("Requested "+lang+" voice not installed: "+requested)
                return requested
            for name in preferred:
                if name in names:return name
            if names:return names[0]
            raise ValueError("No installed macOS "+lang+" voice. Install a system voice in Accessibility settings.")
        self.english=select("en",english,("Samantha","Daniel","Alex","Karen"))
        self.russian=select("ru",russian,("Milena","Yuri","Katya"))

    def render(self,text,condition,seed,*,spelling=False,variant=0,letter_style=None):
        # Split Russian/English runs for actual code switching rather than
        # asking a single monolingual voice to read both alphabets.
        segments=re.findall(r"[А-Яа-яЁё][А-Яа-яЁё\s,.:!?—-]*|[^А-Яа-яЁё]+",text)
        letters=text.lower().split()
        spelling=bool(spelling and letters and all(re.fullmatch(r"[a-z]",letter) for letter in letters))
        if spelling:
            # Render each actual intended letter as its spoken name, not a
            # lower-case word fragment (macOS may omit an unstressed a).
            names=dict(zip("abcdefghijklmnopqrstuvwxyz",("ay","bee","see","dee","ee","eff","gee","aitch","eye","jay","kay","el","em","en","oh","pee","cue","ar","ess","tee","you","vee","double you","ex","why","zee")))
            # A written phonetic name such as "ay" can be pronounced
            # differently by system voices. Use literal capital letters
            # first; retain the alternate rendering for stress/recovery.
            style=letter_style or ("literal" if variant%2==0 else "names")
            if style=="literal":segments=[letter.upper()+"." for letter in letters]
            elif style=="names":segments=[names[letter] for letter in letters]
            else:raise ValueError("Unknown spelling rendering style")
        if condition in ("silence","noise_only") and not text.strip():
            source=quantize(np.sin(np.arange(RATE*2)*2*np.pi*220/RATE)*.1)
        else:
            parts=[]
            rate=260 if condition=="fast" else 95 if condition=="slow" else (175,145,205,120)[variant%4]
            for segment in segments:
                if not segment.strip() or not any(c.isalnum() for c in segment):continue
                voice=self.russian if re.search(r"[А-Яа-яЁё]",segment) else self.english
                key=hashlib.sha256((voice+"\0"+str(rate)+"\0"+segment).encode()).hexdigest()[:24]
                target=self.cache/(key+".wav")
                if not target.is_file():
                    aiff=self.cache/(key+".aiff")
                    source_text=self.cache/(key+".txt")
                    sync_bytes(source_text,segment.encode("utf-8"))
                    try:
                        self.run(["say","-v",voice,"-r",str(rate),"-o",str(aiff),"-f",str(source_text)],timeout=30)
                        self.run(["afconvert","-f","WAVE","-d","LEI16@16000","-c","1",str(aiff),str(target)],timeout=20)
                        decode(target)
                    except BaseException:
                        target.unlink(missing_ok=True)
                        raise
                    finally:
                        aiff.unlink(missing_ok=True)
                        source_text.unlink(missing_ok=True)
                parts.append(decode(target))
            if not parts:raise ValueError("No pronounceable student text")
            gap=int(RATE*(.50+.10*(variant%3))) if spelling else RATE//10
            source=(b"\0\0"*gap).join(parts)
        return transform(source,condition,seed)
