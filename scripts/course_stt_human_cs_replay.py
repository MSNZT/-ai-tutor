#!/usr/bin/env python3
"""RU/EN CS-FLEURS read/test: реальные дикторы, без TTS, обучения и API."""
import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import math
from pathlib import Path, PurePosixPath
import statistics
import time

import course_stt_codeswitch_training as cs
import course_stt_signal_context as audit
from course_stt_groq_synthetic import PROMPTS
from course_stt_groq_local_replay import whisper_snapshot
from course_stt_whisper_codeswitch import SETTINGS
from course_stt_quality import atomic, file_sha, get, production_pcm
from course_qwen_smoke import read_audio
from course_stt_codeswitch import score
from report_paths import REPORTS, resolve_report_path

OUT = REPORTS/"stt-human-cs-replay-v1"
ROOT = "read/test"
COUNT = 128
ARMS = ("whisper-neutral","whisper-mixed-prompt","qwen-neutral","qwen-mixed-prompt")
# Изменён только eval, а не отбор или PCM-конверсия предыдущей версии.
PREVIOUS_PANEL_CODE_SHA = "f309d0d8cfd50c32bae4e53214a098bdfe3d63b23a46cb7a5fc04641d8259e3d"


def source_identity():
    code=Path(__file__).parent
    return dict(repo=cs.REPO,revision=cs.REV,license=cs.LICENSE,split=ROOT,
                language="rus-eng",count=COUNT,max_duration=cs.MAX_DURATION,
                code={p:file_sha(code/p) for p in (Path(__file__).name,
                      "course_stt_codeswitch_training.py","course_stt_groq_local_replay.py")})


def freeze(out):
    manifest=out/"panel.LOCAL.json"
    if manifest.exists():
        return panel(out)
    print("Скачиваем только read/test: метаданные и выбранные RU/EN записи людей.",flush=True)
    metadata=cs.metadata(cs.download(ROOT+"/metadata.jsonl"),ROOT)
    chosen=cs.select(metadata,COUNT,set(),set(),"test")
    if any(not r["remote"] for r in chosen):
        from huggingface_hub import HfApi
        names=defaultdict(list)
        for item in HfApi().list_repo_files(cs.REPO,repo_type="dataset",revision=cs.REV,token=False):
            p=PurePosixPath(item)
            if item.startswith(ROOT+"/") and p.suffix.lower() in (".wav",".flac",".mp3"):
                names[p.stem].append(item)
        for r in chosen:
            if not r["remote"]:
                options=names[r["source_id"]]
                if len(options)!=1:
                    raise ValueError("Не найден однозначный WAV: "+r["source_id"])
                r["remote"]=options[0]
    atomic(out/"selection.LOCAL.json",chosen)
    (out/"audio").mkdir(exist_ok=True)

    def convert(r):
        if not r["remote"].startswith(ROOT+"/"):
            raise ValueError("Запрещено использовать синтетические split")
        pcm=cs.ft.encode_pcm(cs.download(r["remote"]).read_bytes(),cs.MAX_DURATION)
        duration=len(pcm)/(2*cs.ft.RATE)
        if not .25<=duration<=cs.MAX_DURATION+.05 or len(pcm)%2 or abs(duration-r["duration"])>.75:
            raise ValueError("Несовпадение длительности: "+r["source_id"])
        import numpy as np
        samples=np.frombuffer(pcm,dtype="<i2")
        if samples.min()==samples.max():
            raise ValueError("Пустая запись: "+r["source_id"])
        uid=cs.order(r["source_id"])[:24]
        path=out/"audio"/(uid+".wav")
        cs.ft.pcm_wave(path,pcm)
        return dict(r,id=uid,audio=str(path),sha256=cs.ft.sha(pcm),seconds=duration)

    rows=[]
    with ThreadPoolExecutor(max_workers=4) as pool:
        for i,r in enumerate(pool.map(convert,chosen),1):
            rows.append(r)
            if i%20==0 or i==len(chosen):
                print(f"Human WAV {i}/{len(chosen)}",flush=True)
    atomic(manifest,dict(identity=source_identity(),rows=rows))
    return panel(out)


def compatible_panel_identity(actual):
    expected=source_identity()
    if actual==expected:
        return True
    expected["code"][Path(__file__).name]=PREVIOUS_PANEL_CODE_SHA
    return actual==expected


def decode_qwen_prompt(qdecode, pcm, mode):
    if mode not in ("qwen-neutral","qwen-mixed-prompt"):
        raise ValueError("Неизвестный режим Qwen")
    # Только в последовательном изолированном eval-процессе. Старый
    # audit.load_decoder читает CONTEXT непосредственно при вызове.
    # Не менять исходник аудита и не инвалидировать прежние отчёты.
    previous=audit.CONTEXT
    try:
        audit.CONTEXT=PROMPTS["mixed-prompt"]
        return qdecode(pcm,mode=="qwen-mixed-prompt")
    finally:
        audit.CONTEXT=previous


def panel(out):
    file=out/"panel.LOCAL.json"
    data=get(file)
    if not compatible_panel_identity(data["identity"]):
        raise ValueError("Изменены данные/код: задай новый --output")
    rows=data["rows"]
    if not cs.MINIMUM["test"]<=len(rows)<=COUNT:
        raise ValueError("Недостаточная панель")
    for key in ("id","sha256","group"):
        if len({r[key] for r in rows})!=len(rows):
            raise ValueError("Дублирование "+key)
    for r in rows:
        if not r["remote"].startswith(ROOT+"/") or cs.clean(r["text"])!=r["text"]:
            raise ValueError("Нарушена граница read/test")
        read_audio(Path(r["audio"]),r["sha256"])
    return rows,file_sha(file)


def evaluate(out,phase,rows,sha):
    path=out/(phase+".LOCAL.json")
    if phase=="whisper":
        import mlx.core as mx
        import mlx_whisper
        mx.set_cache_limit(1024**3)
        model,meta=whisper_snapshot()
        modes=("whisper-neutral","whisper-mixed-prompt")

        def decode(pcm,mode):
            start=time.perf_counter()
            result=mlx_whisper.transcribe(pcm,path_or_hf_repo=str(model),
                       **{**SETTINGS,"initial_prompt":PROMPTS[mode.removeprefix("whisper-")]})
            text=result["text"]
            if not isinstance(text,str) or len(text)>16000 or "\x00" in text:
                raise RuntimeError("Некорректный результат Whisper")
            text=text.strip()
            return dict(text=text,output=text,ms=round(1000*(time.perf_counter()-start),3),retry=0,error=None)

        fingerprint=dict(manifest=sha,meta=meta,settings=SETTINGS,prompts=PROMPTS)
    else:
        import numpy as np
        previous_fingerprint=dict(manifest=sha,model=audit.REPO,revision=audit.REVISION,versions=audit.VERSIONS)
        fingerprint=dict(**previous_fingerprint,prompts=PROMPTS,
                         decoder_sha256=file_sha(Path(audit.__file__)))
        modes=("qwen-neutral","qwen-mixed-prompt")
        qdecode,_,_=audit.load_decoder()

        def decode(pcm,mode):
            pcm,flat=production_pcm(pcm)
            if flat:
                return dict(text="",output="",ms=0.,retry=0,error=None)
            return decode_qwen_prompt(qdecode,np.pad(pcm,(1600,1600)),mode)

    state=get(path) if path.exists() else dict(fingerprint=fingerprint,results={})
    if state["fingerprint"]!=fingerprint:
        # Из прежнего протокола переносится только реально завершённый
        # neutral. Любое другое расхождение требует нового каталога.
        if (phase=="qwen" and state["fingerprint"]==previous_fingerprint
                and all(r["arm"]=="qwen-neutral" and key==r["id"]+":qwen-neutral"
                        and r["id"] in {x["id"] for x in rows}
                        for key,r in state["results"].items())):
            state["fingerprint"]=fingerprint
            atomic(path,state)
        else:
            raise ValueError("Изменён checkpoint или панель")
    if all(r["id"]+":"+a in state["results"] for r in rows for a in modes):
        return
    if phase=="whisper":
        warm=decode(read_audio(Path(rows[0]["audio"]),rows[0]["sha256"]),"whisper-neutral")
        state["cold_ms"]=warm["ms"]
    for i,r in enumerate(rows,1):
        pcm=read_audio(Path(r["audio"]),r["sha256"])
        for arm in (modes if i%2 else modes[::-1]):
            key=r["id"]+":"+arm
            if key in state["results"]:
                continue
            result=decode(pcm,arm)
            if result["error"]:
                raise RuntimeError("Ошибка локального ASR: "+str(result["error"]))
            state["results"][key]=dict(id=r["id"],arm=arm,
                score=score(r["text"],None,{**result,"output":result["text"]}),
                runtime_score=score(r["text"],None,result),text=result["text"])
            atomic(path,state)
        if i%10==0 or i==len(rows):
            print(f"{phase}: {i}/{len(rows)}",flush=True)


def metrics(items):
    def total(k):return sum(r[k] for r in items)
    def rate(a,b):return round(100*total(a)/total(b),2) if total(b) else None
    ms=sorted(r["ms"] for r in items)
    return dict(n=len(items),exact=total("exact"),words=total("words"),edits=total("edits"),
                wer=rate("edits","words"),en_wer=rate("en_edits","en_words"),
                ru_wer=rate("ru_edits","ru_words"),en_edits=total("en_edits"),ru_edits=total("ru_edits"),
                empty=total("empty"),p50_ms=round(statistics.median(ms),2) if ms else None,
                p95_ms=ms[math.ceil(.95*len(ms))-1] if ms else None)


def summarize(out,rows,sha):
    arms=defaultdict(dict)
    meta={}
    for phase in ("whisper","qwen"):
        path=out/(phase+".LOCAL.json")
        if path.exists():
            state=get(path)
            if state["fingerprint"]["manifest"]!=sha:
                raise ValueError("Журнал от другой панели")
            meta[phase]=state["fingerprint"]
            for r in state["results"].values():
                arms[r["arm"]][r["id"]]=r["score"]
    common=set.intersection(*(set(arms.get(a,{})) for a in ARMS))
    groups={"all":common,"short_english_insert":{i for i in common if arms[ARMS[0]][i]["en_words"]<=2}}
    result={name:{a:metrics([arms[a][i] for i in sorted(ids)]) for a in ARMS} for name,ids in groups.items()}
    paired={}
    for left,right in ((ARMS[0],ARMS[1]),(ARMS[2],ARMS[3]),(ARMS[2],ARMS[1]),(ARMS[3],ARMS[1])):
        paired[left+" vs "+right]=dict(
            gains=sum(not arms[left][i]["exact"] and arms[right][i]["exact"] for i in common),
            losses=sum(arms[left][i]["exact"] and not arms[right][i]["exact"] for i in common),
            oracle=sum(arms[left][i]["exact"] or arms[right][i]["exact"] for i in common))
    report=dict(protocol="human-cs-fleurs-read-v1",dataset=get(out/"panel.LOCAL.json")["identity"],manifest_sha256=sha,
                n=len(rows),speakers=len({r["speaker"] for r in rows}),counts={a:len(arms.get(a,{})) for a in ARMS},
                complete=len(common)==len(rows),meta=meta,paired=paired,metrics=result,
                note="Read speech, не спонтанная речь. После использования для выбора режима это development benchmark, не финальный holdout.",
                records={i:{a:arms[a][i] for a in ARMS} for i in sorted(common)})
    atomic(out/"share.json",report)
    for a,v in result["all"].items():
        print(a,f'{v["exact"]}/{v["n"]}, WER={v["wer"]}%',flush=True)
    print("Для передачи:",out/"share.json",flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase",choices=("prepare","whisper","qwen"),required=True)
    parser.add_argument("--allow-noncommercial",action="store_true")
    parser.add_argument("--output",type=Path,default=OUT)
    a=parser.parse_args()
    if not a.allow_noncommercial:
        parser.error("Требуется --allow-noncommercial: только исследовательская оценка CC-BY-NC-4.0")
    out=resolve_report_path(a.output)
    out.mkdir(parents=True,exist_ok=True)
    import fcntl
    with (out/"run.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        rows,sha=freeze(out) if a.phase=="prepare" else panel(out)
        if a.phase!="prepare":
            evaluate(out,a.phase,rows,sha)
        summarize(out,rows,sha)


if __name__=="__main__":
    main()
