#!/usr/bin/env python3
"""Без сети: локальные Whisper/Qwen на WAV ранее выполненного теста Groq."""
import argparse
from collections import defaultdict
import math
from pathlib import Path
import time

import course_stt_groq_synthetic as groq
import course_stt_signal_context as audit
from course_stt_quality import atomic, file_sha, get, production_pcm
from course_stt_codeswitch import read_wav, score
from course_stt_whisper_codeswitch import MODELS, SETTINGS, model_versions
from report_paths import REPORTS, resolve_report_path

OUT = REPORTS/"stt-groq-local-replay-v1"
REVIEW = {
    14: "confirmed",
    18: "probably_ok",
    26: "uncertain_fast",
    27: "invalid_tts",
}
IDS = set(range(1, len(groq.TEXTS)+1))
LOCAL_ARMS = ("whisper-neutral", "whisper-mixed-prompt", "qwen-neutral")


def panel(source):
    path = source/"manifest.LOCAL.json"
    manifest = get(path)
    if manifest["fingerprint"]["text"] != groq.TEXTS or set(manifest["clips"]) != {str(i) for i in IDS}:
        raise ValueError("Нужны те же 36 WAV, которые были отправлены в Groq")
    for i in sorted(IDS):
        read_wav(groq.wav_path(source,i),manifest["clips"][str(i)]["sha256"])
    return manifest, file_sha(path)


def whisper_snapshot():
    # Только реально необходимые файлы. Отсутствие README/.gitattributes
    # не должно ломать локальное распознавание.
    from huggingface_hub import hf_hub_download
    repo, rev = MODELS["large-v3"]
    cfg = Path(hf_hub_download(repo,"config.json",revision=rev,local_files_only=True,token=False))
    path = cfg.parent
    if path.name != rev or not any((path/name).is_file() for name in ("weights.npz","weights.safetensors")):
        raise FileNotFoundError("Нет полных локальных весов закреплённого Whisper Large-v3")
    return path, dict(model=repo, revision=rev, versions=model_versions())


def measure_whisper(out, source, manifest, sha):
    import mlx.core as mx
    import mlx_whisper
    mx.set_cache_limit(1024**3)
    path, meta = whisper_snapshot()
    journal = out/"whisper.LOCAL.json"
    fingerprint = dict(manifest_sha256=sha, **meta, settings=SETTINGS, prompts=groq.PROMPTS,
                       preprocessing="raw_16k_float_from_PCM16_no_added_padding",
                       code=file_sha(Path(__file__)))
    state = load_state(journal,fingerprint)
    rows = state["rows"]

    def decode(pcm, prompt):
        started = time.perf_counter()
        mx.random.seed(42)
        result = mlx_whisper.transcribe(pcm,path_or_hf_repo=str(path),
                                       **{**SETTINGS,"initial_prompt":groq.PROMPTS[prompt]})
        text = result["text"]
        if not isinstance(text,str) or len(text)>16000 or "\x00" in text:
            raise RuntimeError("Некорректный результат Whisper")
        return dict(text=text.strip(),output=text.strip(),error=None,retry=0,
                    ms=round((time.perf_counter()-started)*1000,3))

    if len(rows) == len(IDS)*len(groq.PROMPTS):
        print("Whisper уже готов",flush=True)
        return
    warm = decode(read_wav(groq.wav_path(source,1),manifest["clips"]["1"]["sha256"]),"neutral")
    state["warmup_ms"] = warm["ms"]
    for i in sorted(IDS):
        pcm = read_wav(groq.wav_path(source,i),manifest["clips"][str(i)]["sha256"])
        prompts = list(groq.PROMPTS)
        if i%2==0:
            prompts.reverse()
        for prompt in prompts:
            key = f"{i}:whisper-{prompt}"
            if key in rows:
                continue
            row = decode(pcm,prompt)
            rows[key] = record(i,row)
            atomic(journal,state)
            print(f"{i:02d}/36 [whisper-{prompt}] {row['text']}",flush=True)


def load_state(path, fingerprint):
    if path.exists():
        state = get(path)
        if state["fingerprint"] != fingerprint:
            raise ValueError("Изменены файлы/настройки; выбери новый --output")
        return state
    return dict(fingerprint=fingerprint,rows={})


def record(i,row):
    return dict(id=i, group=groq.group(i), expected=groq.TEXTS[i-1],
                text=row["text"], wall_ms=row["ms"],
                score=score(groq.TEXTS[i-1],groq.CORRECTED.get(i),{**row,"output":row["text"]}))


def measure_qwen(out, source, manifest, sha):
    import numpy as np
    # Реальный локальный baseline: нейтральный проход + только штатная
    # повторная попытка при чужой письменности; без текста задания.
    journal = out/"qwen.LOCAL.json"
    fingerprint = dict(manifest_sha256=sha, model=audit.REPO, revision=audit.REVISION,
                       versions=audit.VERSIONS, preprocessing="production_pcm+100ms_each_side",
                       code={p.name:file_sha(p) for p in (Path(__file__),Path(audit.__file__))})
    state = load_state(journal,fingerprint)
    if len(state["rows"])==len(IDS):
        print("Qwen уже готов",flush=True)
        return
    decode,meta,_ = audit.load_decoder()
    state["meta"] = meta
    for i in sorted(IDS):
        key = f"{i}:qwen-neutral"
        if key in state["rows"]:
            continue
        pcm,flat = production_pcm(read_wav(groq.wav_path(source,i),manifest["clips"][str(i)]["sha256"]))
        row = dict(text="",output="",ms=0.,retry=0,error=None) if flat else decode(np.pad(pcm,(1600,1600)),False)
        if row["error"]:
            raise RuntimeError("Qwen: "+str(row["error"]))
        r = record(i,row)
        r["runtime_score"] = score(groq.TEXTS[i-1],groq.CORRECTED.get(i),row)
        r["runtime_output"] = row["output"]
        state["rows"][key] = r
        atomic(journal,state)
        print(f"{i:02d}/36 [qwen-neutral] {row['text']}",flush=True)


def slices(ids):
    ids=set(ids)
    return {
        "all_nominal":ids,
        "excluding_invalid":{i for i in ids if REVIEW.get(i)!="invalid_tts"},
        "excluding_invalid_and_uncertain":{i for i in ids if REVIEW.get(i) not in ("invalid_tts","uncertain_fast")},
        "reviewed_confirmed_or_probable":{i for i in ids if REVIEW.get(i) in ("confirmed","probably_ok")},
    }


def pair_metrics(a,b):
    common=set(a)&set(b)
    result={}
    for name, ids in slices(common).items():
        pairs=[(a[i],b[i]) for i in sorted(ids)]
        result[name]=dict(ids=sorted(ids),n=len(ids),
                          left=groq.metrics([x for x,y in pairs]),right=groq.metrics([y for x,y in pairs]),
                          exact_gains=sum(not x["score"]["exact"] and y["score"]["exact"] for x,y in pairs),
                          exact_losses=sum(x["score"]["exact"] and not y["score"]["exact"] for x,y in pairs))
    return result


def summarize(out, source, sha):
    arms=defaultdict(dict)
    meta={}
    cloud=get(source/"share.json")
    if cloud["protocol"]!="groq-vox-synthetic-v1" or cloud["identity"]["manifest_sha256"]!=sha:
        raise ValueError("Отчёт Groq не соответствует WAV")
    for key,r in cloud["records"].items():
        prefix,arm=key.split(":",1)
        if int(prefix)!=r["id"] or r["id"] not in IDS or r["expected"]!=groq.TEXTS[r["id"]-1]:
            raise ValueError("Некорректная запись Groq")
        if arm.startswith("large-v3-"):
            arms["groq-"+arm.removeprefix("large-v3-")][r["id"]]=r
    for engine in ("whisper","qwen"):
        path=out/(engine+".LOCAL.json")
        if not path.exists():
            continue
        state=get(path)
        if state["fingerprint"]["manifest_sha256"]!=sha:
            raise ValueError("Локальный журнал от другой панели")
        meta[engine]=state["fingerprint"]
        for key,r in state["rows"].items():
            prefix,arm=key.split(":",1)
            if int(prefix)!=r["id"] or r["id"] not in IDS or r["expected"]!=groq.TEXTS[r["id"]-1] or arm not in LOCAL_ARMS:
                raise ValueError("Некорректная запись локального журнала")
            arms[arm][r["id"]]=r
    decisions={}
    for left,right in (("groq-neutral","whisper-neutral"),
                       ("groq-mixed-prompt","whisper-mixed-prompt"),
                       ("groq-neutral","qwen-neutral"),
                       ("groq-mixed-prompt","qwen-neutral"),
                       ("whisper-neutral","qwen-neutral")):
        if arms.get(left) and arms.get(right):
            decisions[left+" vs "+right]=pair_metrics(arms[left],arms[right])
    report=dict(protocol="groq-local-replay-v1", manifest_sha256=sha,
                review={str(i):REVIEW.get(i,"unreviewed") for i in sorted(IDS)},
                note="Синтетический текст не подтверждён для большинства WAV. Срезы exploratory, не release gate.",
                counts={name:len(rows) for name,rows in arms.items()},
                cloud_complete=cloud["complete"],local_meta=meta,paired=decisions,
                records={str(i):{name:rows[i] for name,rows in arms.items() if i in rows} for i in sorted(IDS)})
    atomic(out/"share.json",report)
    for name,result in decisions.items():
        a=result["excluding_invalid_and_uncertain"]
        if "all" in a["left"] and "all" in a["right"]:
            print(name, f'точно {a["left"]["all"]["exact"]} -> {a["right"]["all"]["exact"]} / {a["n"]}',flush=True)
    print("Отчёт:",out/"share.json",flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase",choices=("whisper","qwen","report"),required=True)
    parser.add_argument("--source",type=Path,default=groq.OUT)
    parser.add_argument("--output",type=Path,default=OUT)
    a=parser.parse_args()
    source=resolve_report_path(a.source)
    out=resolve_report_path(a.output)
    if source==out:
        raise ValueError("Нужен отдельный каталог для локального сравнения")
    out.mkdir(parents=True,exist_ok=True)
    import fcntl
    with (out/"run.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        manifest,sha=panel(source)
        if a.phase=="whisper":
            measure_whisper(out,source,manifest,sha)
        elif a.phase=="qwen":
            measure_qwen(out,source,manifest,sha)
        summarize(out,source,sha)


if __name__=="__main__":
    main()
