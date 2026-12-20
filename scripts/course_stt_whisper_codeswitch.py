#!/usr/bin/env python3
"""Парное сравнение многоязычных Whisper на замороженных WAV VoxCPM2.

Без новой озвучки, подсказок, форсирования языка и изменений репетитора.
Один отдельный процесс на checkpoint; сравнение с сохранённым Qwen.
"""
import argparse
import importlib.metadata
import os
from pathlib import Path
import resource
import statistics
import subprocess
import sys
import time

from course_stt_codeswitch import (ARMS, PLAN, CASES, OUT as SOURCE, read_wav, score)
from course_stt_quality import atomic, file_sha, get, production_pcm
from course_qwen_runtime import RATE, supported_course_script, REPO, REVISION, VERSIONS
from report_paths import REPORTS, resolve_report_path

OUT = REPORTS / "stt-whisper-codeswitch-v1"
MODELS = {
    "small": ("mlx-community/whisper-small-mlx", None),
    "medium": ("mlx-community/whisper-medium-mlx", None),
    "large-v2": ("mlx-community/whisper-large-v2-mlx", None),
    "large-v3": ("mlx-community/whisper-large-v3-mlx", "49e6aa286ad60c14352c404340ded53710378a11"),
    "turbo": ("mlx-community/whisper-turbo", "ec8e501925a1e2e85b082740a208c37ff6c4f59a"),
}
SETTINGS = dict(language=None, task="transcribe", temperature=0.,
                initial_prompt=None, condition_on_previous_text=False, verbose=None)
GROUPS = ("all", "mixed", "en", "ru", "ru-en", "en-ru", "ru-en-ru", "en-ru-en", "multi", "noise")
QWEN_NAMES = {arm:"qwen-"+arm for arm in ARMS}


def panel(source):
    """Проверяем содержимое, идентичность WAV и неизменность старого отчёта."""
    manifest = source/"manifest.LOCAL.json"
    baseline = source/"share.json"
    state, prior = get(manifest), get(baseline)
    clips = state["clips"]
    if state["fingerprint"]["plan"] != [list(c) for c in PLAN] or set(clips) != set(CASES):
        raise ValueError("Набор WAV не совпадает с исходным тестом")
    qwen = prior["qwen"]
    if (prior["protocol"]!="synthetic-codeswitch-v1" or prior["complete"] is not True
            or prior["count"]!=len(PLAN) or qwen["manifest_sha256"]!=file_sha(manifest)
            or qwen["model"]!=REPO or qwen["revision"]!=REVISION or qwen["versions"]!=VERSIONS):
        raise ValueError("Нужен завершённый исходный отчёт Qwen для тех же WAV")
    records = {r["id"]:r for r in prior["records"]}
    if len(prior["records"])!=len(PLAN) or set(records)!=set(CASES):
        raise ValueError("Неполный или дублированный отчёт Qwen")
    frozen = []
    for cid,group,ref,corrected in PLAN:
        r = records[cid]
        sha = clips[cid]["sha256"]
        path = source/"audio"/(cid+".wav")
        read_wav(path,sha)
        if (r["script"],r["group"],r["unwanted_correction"],r["wav_sha256"])!=(ref,group,corrected,sha):
            raise ValueError("Отчёт не соответствует WAV: "+cid)
        for arm in ARMS:
            if score(ref,corrected,r["variants"][arm])!=r["scores"][arm]:
                raise ValueError("Не совпадают метрики Qwen: "+cid)
        frozen.append(dict(id=cid,group=group,script=ref,unwanted_correction=corrected,wav_sha256=sha,
                           signal=r["signal"],flat=r["flat"],
                           variants={QWEN_NAMES[a]:r["variants"][a] for a in ARMS},
                           scores={QWEN_NAMES[a]:r["scores"][a] for a in ARMS}))
    code = Path(__file__).parent
    identity = dict(manifest_sha256=file_sha(manifest),qwen_report_sha256=file_sha(baseline),
                    qwen_model=qwen["model"],qwen_revision=qwen["revision"],settings=SETTINGS,
                    code={p:file_sha(code/p) for p in (Path(__file__).name,"course_stt_codeswitch.py",
                        "course_stt_quality.py","course_qwen_runtime.py","course_qwen_mask_audit.py")})
    return frozen,identity,prior["tts"]


def input_pcm(path, sha):
    import numpy as np
    # Точная та же конверсия и 100 мс паддинга, что в тесте Qwen.
    pcm,flat = production_pcm(read_wav(path,sha))
    return np.pad(pcm,(1600,1600)),flat


def decode_row(audio,flat,decode):
    """Один проход, без скрытого повторного распознавания и языкового oracle."""
    if flat:
        return dict(text="",output="",language=None,error=None,retry=0,ms=0.)
    t = time.perf_counter()
    try:
        result = decode(audio)
        text = result["text"]
        if not isinstance(text,str) or len(text)>16000 or "\x00" in text:
            raise ValueError("Некорректный ответ ASR")
        text = text.strip()
        lang = result.get("language")
        return dict(text=text,output=text if supported_course_script(text) else "",
                    language=lang if isinstance(lang,str) else None,error=None,retry=0,
                    ms=round((time.perf_counter()-t)*1000,3))
    except Exception as exc:
        return dict(text="",output="",language=None,error=type(exc).__name__,retry=0,
                    ms=round((time.perf_counter()-t)*1000,3))


def snapshot(name, prior_revision, download):
    from huggingface_hub import snapshot_download
    repo,pinned = MODELS[name]
    revision = pinned or prior_revision
    def usable(path):
        return (path/"config.json").is_file() and any((path/f).is_file()
                for f in ("weights.npz","weights.safetensors"))
    kw = dict(repo_id=repo, revision=revision, token=False)
    try:
        path = Path(snapshot_download(**kw,local_files_only=True))
        if usable(path):
            return path
    except Exception:
        if not download:
            raise
    if not download:
        raise FileNotFoundError("Нет полных локальных весов")
    print("Скачивание только отсутствующих файлов:",repo,flush=True)
    path = Path(snapshot_download(**kw,allow_patterns=["config.json","weights.npz","weights.safetensors"],
                                  max_workers=3))
    if not usable(path):
        raise FileNotFoundError("Не найдены config.json и веса")
    if revision and path.name!=revision:
        raise ValueError("Не совпадает ревизия Whisper")
    return path


def model_versions():
    return {k:importlib.metadata.version(k) for k in ("mlx","mlx-whisper","huggingface-hub")}


def worker(source,out,name,path):
    import mlx.core as mx
    import mlx_whisper
    mx.set_cache_limit(1024**3)
    records,identity,_ = panel(source)
    journal = out/(name+".LOCAL.json")
    meta = dict(model=MODELS[name][0],revision=path.name,versions=model_versions())
    fingerprint = dict(panel=identity,**meta)
    if journal.exists():
        state = get(journal)
        if state["fingerprint"]!=fingerprint:
            raise ValueError("Ревизия/окружение/данные изменились; используй новый --output")
    else:
        state = dict(fingerprint=fingerprint,rows={},cold_ms=[],peak_mlx_bytes=0,peak_rss_bytes=0)
    rows = state["rows"]
    if not set(rows)<=set(CASES):
        raise ValueError("Неизвестный клип в журнале")
    if len(rows)==len(PLAN):
        print(name,"уже полностью готов",flush=True)
        return

    def decode(audio):
        mx.random.seed(42)
        return mlx_whisper.transcribe(audio,path_or_hf_repo=str(path),**SETTINGS)

    # Первая загрузка лениво происходит в transcribe. Отдельно измеряем
    # холодный вызов на одном PCM, не включаем его в тёплую статистику.
    first = records[0]
    audio,flat = input_pcm(source/"audio"/(first["id"]+".wav"),first["wav_sha256"])
    warm = decode_row(audio,flat,decode)
    if warm["error"]:
        raise RuntimeError("Первый вызов Whisper: "+warm["error"])
    state["cold_ms"].append(warm["ms"])
    atomic(journal,state)
    for r in records:
        cid = r["id"]
        if cid in rows:
            continue
        pcm,flat = input_pcm(source/"audio"/(cid+".wav"),r["wav_sha256"])
        if flat!=r["flat"]:
            raise ValueError("Не совпадает flat guard: "+cid)
        result = decode_row(pcm,flat,decode)
        rows[cid] = dict(variant=result,score=score(r["script"],r["unwanted_correction"],result))
        state["peak_mlx_bytes"] = max(state["peak_mlx_bytes"],int(mx.get_peak_memory()))
        state["peak_rss_bytes"] = max(state["peak_rss_bytes"],int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss))
        atomic(journal,state)
        print(f"{name}: {len(rows)}/{len(PLAN)} | {cid}",flush=True)


def aggregate(records,engines):
    out = {}
    for group in GROUPS:
        selected = [r for r in records if group=="all" or r["group"]==group or
                    (group=="mixed" and r["group"] not in ("en","ru","noise"))]
        out[group] = {}
        for engine in engines:
            pairs = [(r["scores"]["qwen-baseline"],r["scores"][engine])
                     for r in selected if engine in r["scores"]]
            speech = [s for _,s in pairs if s["words"]]
            words,en,ru = (sum(s[k] for s in speech) for k in ("words","en_words","ru_words"))
            edits,ee,re = (sum(s[k] for s in speech) for k in ("edits","en_edits","ru_edits"))
            times = sorted(s["ms"] for s in speech)
            out[group][engine] = dict(n=len(pairs),speech_n=len(speech),words=words,edits=edits,
                script_wer_pct=round(100*edits/words,2) if words else None,
                en_words=en,en_edits=ee,en_wer_pct=round(100*ee/en,2) if en else None,
                ru_words=ru,ru_edits=re,ru_wer_pct=round(100*re/ru,2) if ru else None,
                **{k:sum(s[k] for _,s in pairs) for k in ("exact","en_exact","correction","empty","noise_output","error","retry")},
                pattern_exact=sum(s["pattern_exact"] for s in speech),
                exact_gains=sum(not a["exact"] and b["exact"] for a,b in pairs),
                exact_losses=sum(a["exact"] and not b["exact"] for a,b in pairs),
                median_ms=round(statistics.median(times),2) if times else None,
                p95_ms=round(times[(95*len(times)+99)//100-1],2) if times else None)
    return out


def export(source,out,names,status):
    records,identity,tts = panel(source)
    engines = list(QWEN_NAMES.values())
    models = {}
    for name in names:
        j = out/(name+".LOCAL.json")
        models[name] = dict(repo=MODELS[name][0],status=status.get(name,"pending"),n=0)
        if not j.exists():
            continue
        state = get(j)
        if state["fingerprint"]["panel"]!=identity or state["fingerprint"]["model"]!=MODELS[name][0]:
            raise ValueError("Журнал от другого теста: "+name)
        key = "whisper-"+name
        models[name].update(n=len(state["rows"]),revision=state["fingerprint"]["revision"],
                            versions=state["fingerprint"]["versions"],cold_ms=state["cold_ms"],
                            peak_mlx_bytes=state["peak_mlx_bytes"],peak_rss_bytes=state["peak_rss_bytes"])
        if not state["rows"]:
            continue
        engines.append(key)
        for r in records:
            saved = state["rows"].get(r["id"])
            if saved is not None:
                r["variants"][key] = saved["variant"]
                r["scores"][key] = saved["score"]
    summary = aggregate(records,engines)
    screen = {}
    for name in names:
        engine = "whisper-"+name
        if models[name]["n"]!=len(PLAN):
            continue
        b,c = summary["mixed"]["qwen-baseline"],summary["mixed"][engine]
        s = dict(mixed_exact_gain=c["exact"]-b["exact"],
                 mixed_en_edit_reduction=b["en_edits"]-c["en_edits"],
                 no_new_noise_empty_or_correction=not any(
                     not r["scores"]["qwen-baseline"][k] and r["scores"][engine][k]
                     for r in records for k in ("noise_output","empty","correction")),
                 no_pure_regression=all(
                     summary[g][engine]["edits"]<=summary[g]["qwen-baseline"]["edits"] and
                     summary[g][engine]["exact"]>=summary[g]["qwen-baseline"]["exact"] for g in ("en","ru")))
        s["worth_human_validation"] = bool(s["mixed_exact_gain"]>=3 and
            s["mixed_en_edit_reduction"]>0 and s["no_new_noise_empty_or_correction"] and
            s["no_pure_regression"] and not summary["all"][engine]["error"])
        screen[name] = s
    atomic(out/"share.json",dict(protocol="whisper-codeswitch-v1",panel=identity,tts=tts,models=models,
             complete=all(m["n"]==len(PLAN) for m in models.values()),total=len(PLAN),
             summary=summary,exploratory_screen=screen,records=records,
             limits=["Те же синтетические записи и текст сценария, не проверенная человеком разметка.",
                     "Whisper использует автоматический язык, не oracle; модельная внутренняя обработка отличается.",
                     "Не приёмка продукта и не решение о смене ASR."]))


def run(a):
    source,out = a.source,a.output
    _,identity,_ = panel(source)
    # Проверяем библиотеку до любых загрузок.
    model_versions()
    receipt = out/"run.LOCAL.json"
    if receipt.exists():
        old = get(receipt)
        if old!=identity:
            raise ValueError("Исходные данные или код изменились; укажи новый --output")
    else:
        atomic(receipt,identity)
    status = {}
    names = list(dict.fromkeys(a.models))
    for name in names:
        journal = out/(name+".LOCAL.json")
        prior_revision = get(journal)["fingerprint"]["revision"] if journal.exists() else None
        try:
            path = snapshot(name,prior_revision,a.download_missing)
        except Exception as exc:
            status[name] = "snapshot-unavailable:"+type(exc).__name__
            print(name,status[name],flush=True)
            export(source,out,names,status)
            continue
        # HF offline включается ДО импорта библиотеки в новом процессе.
        env = dict(os.environ,HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1")
        print(f"START {name} | {path.name}",flush=True)
        result = subprocess.run([sys.executable,"-u",str(Path(__file__).resolve()),
                    "--source",str(source),"--output",str(out),"--worker",name,
                    "--snapshot",str(path)],env=env)
        status[name] = "finished" if result.returncode==0 else f"worker-exit-{result.returncode}"
        export(source,out,names,status)
    print("Отчёт:",out/"share.json",flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",type=Path,default=SOURCE)
    p.add_argument("--output",type=Path,default=OUT)
    p.add_argument("--models",nargs="+",choices=MODELS,default=list(MODELS))
    p.add_argument("--download-missing",action="store_true")
    p.add_argument("--worker",choices=MODELS,help=argparse.SUPPRESS)
    p.add_argument("--snapshot",type=Path,help=argparse.SUPPRESS)
    a = p.parse_args()
    a.source = a.source.expanduser().resolve()
    a.output = resolve_report_path(a.output)
    if a.output==a.source:
        p.error("Выходной каталог должен отличаться от исходного теста")
    a.output.mkdir(parents=True,exist_ok=True)
    if a.worker:
        worker(a.source,a.output,a.worker,a.snapshot)
    else:
        run(a)


if __name__=="__main__":
    main()
