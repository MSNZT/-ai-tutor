"""Create one frozen local corpus. Engines never see labels or expected answers."""
import hashlib
import io
import json
from pathlib import Path
import random
import re
import subprocess
import wave
import zipfile
from collections import defaultdict, Counter
from voice_beta_audio import MacStudentVoice, transform, quantize
from voice_beta_journal import wav_bytes, sync_json
from voice_beta_tester import inventory
from course.short_transcript import spelling_task
from stt_bench_metrics import normalized, canonical
import numpy as np

GAPS=[
    ("come","comb"),("eat","eight"),("write","white"),("book","boot"),
    ("sheep","ship"),("ship sheep","sheep ship"),("teethe","teeth"),
    ("s a m","s i m"),("a l e x","i l e x"),("m i a","m e a"),
    ("may sixth","may fifth"),("june ninth","june eighth"),
    ("what colour is it","what colour was it"),
    ("i","bye"),("i am sam","i am alex"),("i am fine","i am tired"),
    ("i don't know","i know"),("twenty","twelve"),("fifty","fifteen"),
]
PHRASES=[
    ("en","Could you say that again, please?"),("en","I am learning English because I want to travel."),
    ("en","I usually have breakfast at seven, but today I got up late."),
    ("en","My sister works in a small shop near the station."),
    ("en","Yesterday I went to the supermarket and bought some bread and milk."),
    ("en","I don't remember the word, but I think it means something like a small bag."),
    ("ru","Я не помню, как это сказать."),("ru","Можешь повторить немного медленнее?"),
    ("ru","Я знаю это слово, но не уверен в произношении."),
    ("mixed","Как правильно сказать I am learning English?"),
    ("mixed","Я не понимаю разницу между ship и sheep."),
    ("mixed","Объясни, пожалуйста, почему здесь нужно do not."),
]
# Target-independent probes; no homophone substitution is permitted in scoring.
STRESS=["quiet","noise10","noise0","clipping","dropout","pause","fast","slow","far"]

def utility(command,*,capture=False,timeout=60):
    r=subprocess.run(command,stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                     stderr=subprocess.PIPE,timeout=timeout,check=True)
    return r.stdout

def pcm_from_wav(raw):
    with wave.open(io.BytesIO(raw),"rb") as w:
        if (w.getnchannels(),w.getsampwidth(),w.getframerate(),w.getcomptype())!=(1,2,16000,"NONE"):
            raise ValueError("Unexpected WAV format")
        if not 1<=w.getnframes()<=16000*30:raise ValueError("WAV length outside benchmark")
        pcm=w.readframes(w.getnframes())
        if len(pcm)!=2*w.getnframes():raise ValueError("Truncated WAV")
        return pcm

def lang(text):
    ru=bool(re.search(r"[А-Яа-яЁё]",text));en=bool(re.search(r"[A-Za-z]",text))
    return "mixed" if ru and en else "ru" if ru else "en"

def category(text):
    words=normalized(text).split()
    if not words:return "no_speech"
    if len(words)>1 and all(re.fullmatch(r"[a-z]",w) for w in words):return "spelling"
    if len(words)==1:return "word"
    if len(words)<=4:return "short"
    return "sentence"

def select_archive(archive,limit,seed):
    """Sample by source condition/category/language, not by previous ASR success."""
    steps=inventory()
    with zipfile.ZipFile(archive) as z:
        names=set(z.namelist())
        actions=[json.loads(line) for line in z.read("actions.jsonl").splitlines() if line.strip()]
        probes={(r["session"],r["turn"]):r for r in actions if r.get("kind")=="probe"}
        buckets=defaultdict(list)
        for r in actions:
            if r.get("kind")!="student_audio":continue
            p=probes.get((r["session"],r["turn"]))
            if not p:continue
            name="audio/"+r.get("file","")
            if name not in names or Path(name).name!=r.get("file"):continue
            condition=p.get("condition","clean")
            text="" if condition in ("silence","noise_only") else p.get("text","")
            if not isinstance(text,str) or len(text)>500:continue
            cat=category(text)
            step=steps.get(p.get("task"),{})
            buckets[(condition,cat,lang(text))].append((name,p,text,step))
        rng=random.Random(seed)
        for bucket in buckets.values():rng.shuffle(bucket)
        # Interleave strata; deduplicate PCM later, before counting toward limit.
        keys=sorted(buckets)
        seen=set(); selected=[]
        while keys and len(selected)<limit:
            remaining=[]
            for key in keys:
                if len(selected)>=limit:break
                name,p,text,step=buckets[key].pop()
                if buckets[key]:remaining.append(key)
                try:pcm=pcm_from_wav(z.read(name))
                except (ValueError,wave.Error,EOFError):continue
                digest=hashlib.sha256(pcm).hexdigest()
                if digest in seen:continue
                seen.add(digest)
                selected.append((pcm,dict(reference=text,source="historical",condition=p["condition"],
                    category=category(text),language=lang(text),speaker="archive",
                    task=p.get("task"),origin=name,spelling=spelling_task(step) if step else category(text)=="spelling",
                    short_hint=step.get("kind")=="model" and len(normalized(text).split())<=4)))
            keys=remaining
        return selected

def build(directory,archive,*,limit=180,seed=42,voice_limit=2):
    directory=Path(directory); directory.mkdir(parents=True,exist_ok=False)
    (directory/"audio").mkdir()
    cache=directory/"render-cache"; cache.mkdir()
    listing=utility(["say","-v","?"],capture=True).decode("utf-8",errors="replace")
    names=[m[1].strip() for line in listing.splitlines() if (m:=re.match(r"^(.+?)\s+en_[A-Z]{2}\s+#",line))]
    names=list(dict.fromkeys(names))
    order=list(dict.fromkeys(["Samantha","Daniel","Alex","Karen",*names]))
    speakers=[name for name in order if name in names][:voice_limit]
    if not speakers:raise ValueError("No installed English macOS voice")
    cases=[];seen={};duplicates=0;conflicts=0
    def add(pcm,**meta):
        nonlocal duplicates,conflicts
        digest=hashlib.sha256(pcm).hexdigest()
        if digest in seen:
            duplicates+=1
            if normalized(seen[digest])!=normalized(meta["reference"]):conflicts+=1
            return
        seen[digest]=meta["reference"]
        cid=f"{len(cases)+1:05d}"
        name=f"audio/{cid}.wav"
        (directory/name).write_bytes(wav_bytes(pcm))
        cases.append({"id":cid,"file":name,"sha256":digest,"duration_s":len(pcm)/32000,**meta})
    # Generate controls first to retain their labels if a historical WAV is
    # identical. Every backend receives exactly these same samples.
    for i,speaker in enumerate(speakers):
        voice=MacStudentVoice(cache,utility,english=speaker)
        for j,(target,wrong) in enumerate(GAPS):
            spelling=category(target)=="spelling"
            for actual,label in ((target,"positive"),(wrong,"negative")):
                phrase=actual if spelling else actual[0].upper()+actual[1:]+"."
                pcm=voice.render(phrase,"clean",seed,spelling=spelling,variant=0,letter_style="literal" if spelling else None)
                add(pcm,reference=actual,target=target,label=label,source="control",condition="clean",
                    category=category(target),language="en",speaker=speaker,spelling=spelling,short_hint=True)
            condition=STRESS[(i*len(GAPS)+j)%len(STRESS)]
            pcm=voice.render(target,condition,seed+j,spelling=spelling,variant=0,letter_style="literal" if spelling else None)
            add(pcm,reference=target,target=target,label="positive",source="control",condition=condition,
                category=category(target),language="en",speaker=speaker,spelling=spelling,short_hint=True)
        for language,text in PHRASES:
            pcm=voice.render(text,"clean",seed,variant=i)
            add(pcm,reference=text,source="fresh",condition="clean",category=category(text),language=language,
                speaker=speaker if language=="en" else voice.russian if language=="ru" else speaker+"+"+voice.russian,
                spelling=False,short_hint=False)
    # Spanish future-language compatibility, only if a system voice exists.
    es=[m[1].strip() for line in listing.splitlines() if (m:=re.match(r"^(.+?)\s+es_[A-Z]{2}\s+#",line))]
    if es:
        for j,text in enumerate(("Hola, ¿cómo estás?","No entiendo. ¿Puedes repetir, por favor?","Me llamo Ana y vivo en Madrid.")):
            aiff=cache/f"es-{j}.aiff"; wav=cache/f"es-{j}.wav"
            utility(["say","-v",es[0],"-o",str(aiff),text])
            utility(["afconvert","-f","WAVE","-d","LEI16@16000","-c","1",str(aiff),str(wav)])
            add(transform(pcm_from_wav(wav.read_bytes()),"clean",seed),reference=text,source="fresh",
                condition="clean",category=category(text),language="es",speaker=es[0],spelling=False,short_hint=False)
    for j in range(3):
        for condition in ("silence","noise_only"):
            pcm=transform(quantize(np.sin(np.arange(16000*(j+1))*2*np.pi*220/16000)*.1),condition,seed+j)
            # silence generator itself always yields two seconds; retain only
            # one identical recording, not an inflated silence denominator.
            add(pcm,reference="",source="control",condition=condition,category="no_speech",
                language="none",speaker="none",spelling=False,short_hint=False)
    if archive:
        for pcm,meta in select_archive(archive,limit,seed):add(pcm,**meta)
    random.Random(seed).shuffle(cases)
    sync_json(directory/"corpus.json",{"schema":1,"seed":seed,"speakers":speakers,
            "spanish_voice":es[0] if es else None,"duplicate_pcm_excluded":duplicates,"conflicting_reference_duplicates":conflicts,
            "counts":dict(Counter(c["source"] for c in cases)),"cases":cases})
    # Blind worker input intentionally excludes reference, language of the
    # utterance, expected label and target. Hints are task modality only.
    sync_json(directory/"blind.json",[{"id":c["id"],"file":c["file"],"spelling":c["spelling"],
                                      "short_hint":c["short_hint"]} for c in cases])
    print("CORPUS:",len(cases),"unique recordings",flush=True)
    return cases
