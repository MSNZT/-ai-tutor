#!/usr/bin/env python3
"""Целевое сравнение двух Whisper с сохранённым Qwen на реальной речи.

Только уже записанные PCM, один процесс на checkpoint, без новой записи,
подсказок к заданию, forced language, VAD или изменений runtime.
"""
import argparse
from collections import Counter, defaultdict
import os
from pathlib import Path
import resource
import subprocess
import sys
import time

from course_qwen_mask_audit import tokens
from course_qwen_smoke import read_audio
from course_stt_codeswitch import sources
from course_stt_edge_silence import prepare_jobs, DEFAULT_PANEL, CV6
from course_stt_quality import (atomic, file_sha, get, production_pcm, score, summarize,
                                sha, rank, MAX_SHORT)
from course_stt_signal_context import frozen, DEFAULT_PRIOR
from course_stt_whisper_codeswitch import decode_row, model_versions, SETTINGS, MODELS
from report_paths import REPORTS, resolve_report_path

OUT = REPORTS/"stt-whisper-human-v1"
# Ровно те checkpoint, которые владелец уже проверил на синтетической панели.
CHECKPOINTS = {"large-v2": (MODELS["large-v2"][0],"cce86229e2765266197fef869ce9f7e2550067ab"),
               "turbo": MODELS["turbo"]}
EXPECTED_VERSIONS = {"mlx":"0.32.5","mlx-whisper":"0.4.3"}
CV_QUOTA = 4
ARMS = ("baseline",*CHECKPOINTS)


def select(records):
    """Фиксированный отбор, независимый от ответов любой модели.

    Все старые целевые короткие, смешанные, личные, живые и шумовые клипы;
    плюс 4 хеш-ранжированных из каждого EN/RU × short/medium/long CV6.
    Испанский сейчас не рассматриваем, но ограничения языка не меняем.
    """
    chosen, cv = [], defaultdict(list)
    for r in records:
        label = r["slice"]
        if label.startswith("cv6_"):
            cv[label].append(r)
        elif (r["subset"]=="live" or label.startswith(("mixed_","personal_","short_"))
                or label in ("digits_en","noise","noise_control","initial_short_en")):
            chosen.append(r)
    for label in sorted(cv):
        chosen.extend(sorted(cv[label],key=lambda r:rank(r["id"]))[:CV_QUOTA])
    ids = {r["id"] for r in chosen}
    if len(ids)!=len(chosen):
        raise ValueError("Повтор ID")
    # Сохраняем исходную последовательность.
    return [r for r in records if r["id"] in ids]


def row_settings(row,flat):
    return dict(row,changes=0,gain=1.,pad=0 if flat else 1600)


def pcm_for(job):
    return job["pcm"] if job["pcm"] is not None else read_audio(Path(job["ref"]["path"]),job["ref"]["sha256"])


def prepare(prior,phonetics,cv6):
    manifest,previous = frozen(prior)
    selected = select(manifest["records"])
    phone = prepare_jobs(phonetics,cv6)
    if not any(j["source"]=="phone" for j in phone):
        raise ValueError("Нет прежних телефонных клипов")
    jobs = []
    for r in selected:
        before = previous[r["id"]]
        jobs.append(dict(ref=r,pcm=None,baseline=before["scores"]["baseline"],flat=before["flat"]))
    phone_hashes = {}
    for j in phone:
        cid = "phonetic-"+str(j["cid"])
        x = j["pcm"]
        _,flat = production_pcm(x)
        phone_hashes[cid] = sha(x.tobytes())
        ref = dict(id=cid,subset="phonetic_"+j["source"],slice=j["variant"],
                   seconds=len(x)/16000.,reference=j["reference"],target="",scoring=j["kind"],
                   sha256=phone_hashes[cid])
        old = j["old"]
        # Старый результат phone уже прошёл фильтр runtime; сырой чужой текст
        # недоступен. Его задержка включает IPC, показывается отдельно.
        row = dict(text=j["old_hypothesis"],output=j["old_hypothesis"],
                   language=old.get("language"),error=None,retry=int(old["mask_recovered"]),
                   ms=old["latency_ms"])
        base = score(ref,row_settings(row,flat))
        if j["kind"]=="verbatim" and any(base[k]!=old[k] for k in ("exact","words","edits")):
            raise ValueError("Расхождение прежней дословной телефонной метрики")
        jobs.append(dict(ref=ref,pcm=x,baseline=base,flat=flat))
    # Хеш проверяется в read_audio / prepare_jobs для всех выбранных,
    # в том числе уже обработанных при предыдущем запуске.
    for j in jobs:
        x = pcm_for(j)
        pcm,flat = production_pcm(x)
        if flat!=j["flat"] or abs(len(pcm)/16000.-j["baseline"]["seconds"])>0.001:
            raise ValueError("Не совпадают размер или flat-признак: "+j["ref"]["id"])
    ids = [j["ref"]["id"] for j in jobs]
    if len(ids)!=len(set(ids)):
        raise ValueError("Дублирование ID")
    identity = dict(prior=file_sha(prior/"share.json"),
                    manifest=file_sha(prior/"manifest.LOCAL.json"),
                    phonetics={n:file_sha(phonetics/n) for n in
                               ("share.json","references.json","blind.json","transcripts.LOCAL.json")},
                    phone_pcm=phone_hashes, selected_ids=ids, settings=SETTINGS,
                    models={k:list(v) for k,v in CHECKPOINTS.items()},cv_quota=CV_QUOTA,
                    code=sources(("course_stt_whisper_human.py","course_stt_whisper_codeswitch.py",
                                  "course_stt_codeswitch.py","course_stt_signal_context.py",
                                  "course_stt_quality.py","course_stt_phonetics.py","course_stt_edge_silence.py",
                                  "course_qwen_runtime.py","course_qwen_smoke.py","course_qwen_mask_audit.py")))
    return jobs,identity


def checked_versions():
    v = model_versions()
    if any(v[k]!=value for k,value in EXPECTED_VERSIONS.items()):
        raise RuntimeError("Нужны прежние версии Whisper/MLX: "+str(EXPECTED_VERSIONS))
    return v


def resolve_model(name):
    from huggingface_hub import snapshot_download
    repo,revision = CHECKPOINTS[name]
    path = Path(snapshot_download(repo,revision=revision,local_files_only=True,token=False))
    if (path.name!=revision or not (path/"config.json").is_file() or
            not any((path/f).is_file() for f in ("weights.npz","weights.safetensors"))):
        raise ValueError("Неверная или отсутствующая локальная ревизия: "+name)
    return path


def run_model(jobs,identity,out,name):
    import mlx.core as mx
    import mlx_whisper
    import numpy as np
    repo,revision = CHECKPOINTS[name]
    v = checked_versions()
    fp = dict(panel=identity,repo=repo,revision=revision,versions=v)
    journal = out/(name+".LOCAL.json")
    if journal.exists():
        state = get(journal)
        if fp!=state["fingerprint"]:
            raise ValueError("Изменились версия/панель/код; другой --output")
    else:
        state = dict(fingerprint=fp,rows={},cold_ms=[],peak_mlx_bytes=0,peak_rss_bytes=0)
    rows = state["rows"]
    if not set(rows)<=set(identity["selected_ids"]):
        raise ValueError("Чужая запись журнала")
    if len(rows)==len(jobs):
        print(name,"уже готов",flush=True)
        return
    path = resolve_model(name)
    mx.set_cache_limit(1024**3)

    def decode(audio):
        mx.random.seed(42)
        return mlx_whisper.transcribe(audio,path_or_hf_repo=str(path),**SETTINGS)

    # Холодный вызов не входит в тёплую метрику. Никаких ключей/надписей.
    first = next(j for j in jobs if not j["flat"])
    pcm,_ = production_pcm(pcm_for(first))
    warm = decode_row(np.pad(pcm,(1600,1600)),False,decode)
    if warm["error"]:
        raise RuntimeError("Первый вызов Whisper: "+warm["error"])
    state["cold_ms"].append(warm["ms"])
    atomic(journal,state)
    for j in jobs:
        r = j["ref"]
        cid = r["id"]
        if cid in rows:
            continue
        pcm,flat = production_pcm(pcm_for(j))
        row = row_settings(decode_row(np.pad(pcm,(1600,1600)),flat,decode),flat)
        # Историческая метрика quality: лексический текст на шуме. Дополнительно
        # сохраняем отдельно непустой сырой вывод, в т.ч. одну пунктуацию.
        numerical = score(dict(r,seconds=j["baseline"]["seconds"]),row)
        numerical["noise_raw_nonempty"] = int(r["scoring"]=="noise" and bool(row["text"]))
        numerical["noise_punctuation_only"] = int(r["scoring"]=="noise" and
                                                       bool(row["text"]) and not tokens(row["text"]))
        rows[cid] = dict(score=numerical,raw=row["text"],output=row["output"])
        state["peak_mlx_bytes"] = max(state["peak_mlx_bytes"],int(mx.get_peak_memory()))
        state["peak_rss_bytes"] = max(state["peak_rss_bytes"],int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss))
        atomic(journal,state)
        if len(rows)%10==0 or len(rows)==len(jobs):
            print(f"{name}: {len(rows)}/{len(jobs)}",flush=True)


def group_labels(s):
    sub,label = s["subset"],s["slice"]
    result = [sub+"/all",sub+"/"+label]
    if sub.startswith("phonetic_"):
        if sub=="phonetic_phone" and label in ("am_like","em_like"):
            result.append("phonetic_phone/am_i_pairs")
        return result
    result.append("quality/all")
    if s["kind"]=="verbatim" and s["seconds"]<=MAX_SHORT:
        result.extend(("quality/short_verbatim",sub+"/short_verbatim"))
    if s["mixed"]:
        result.append("quality/mixed_"+s["kind"])
        result.append(sub+"/mixed_"+s["kind"])
    if s["negative"]:
        result.append("quality/intentional_wrong")
    if s["noise"]:
        result.append("quality/noise")
    if label.startswith("cv6_"):
        result.append("quality/cv6_"+label.rsplit("_",1)[1])
    return list(dict.fromkeys(result))


def pairs(rows,arm):
    items = [(r["scores"]["baseline"],r["scores"][arm]) for r in rows if arm in r["scores"]]
    return dict(n=len(items),
                exact_gains=sum(not a["exact"] and b["exact"] for a,b in items),
                exact_losses=sum(a["exact"] and not b["exact"] for a,b in items),
                new_false_accepts=sum(not a["false_accept"] and b["false_accept"] for a,b in items),
                new_lexical_noise=sum(not a["noise_output"] and b["noise_output"] for a,b in items),
                new_speech_empty=sum(a["kind"] in ("verbatim","proxy","prompt") and
                                     not a["empty"] and b["empty"] for a,b in items),
                lost_mixed=sum(a["mixed_retained"] and not b["mixed_retained"] for a,b in items),
                new_errors=sum(not a["error"] and b["error"] for a,b in items))


def aggregate(rows):
    groups = defaultdict(list)
    for r in rows:
        for label in group_labels(r["scores"]["baseline"]):
            groups[label].append(r)
    result = {}
    for label,rr in groups.items():
        metrics = {}
        for arm in ARMS:
            selected = [{**r["scores"][arm],"flat":r["flat"]} for r in rr if arm in r["scores"]]
            if not selected:
                continue
            m = summarize(selected)
            if arm!="baseline":
                for k in ("noise_raw_nonempty","noise_punctuation_only"):
                    m[k] = sum(s[k] for s in selected)
            metrics[arm] = m
        result[label] = dict(metrics=metrics,paired={a:pairs(rr,a) for a in CHECKPOINTS})
    return result


def screen(metrics,arm):
    """Лишь критерий дальнейшей человеческой проверки, не выпуск."""
    reasons = []
    for label in ("quality/mixed_proxy","quality/mixed_verbatim","quality/short_verbatim",
                  "quality/cv6_en","quality/cv6_ru","phonetic_phone/all"):
        if label not in metrics or arm not in metrics[label]["metrics"]:
            reasons.append(label+": нет данных")
            continue
        m = metrics[label]["metrics"]
        b,c = m["baseline"],m[arm]
        if b["n"]!=c["n"]:
            reasons.append(label+": неполная панель")
        if c["edits"]>b["edits"] or c["proxy_edits"]>b["proxy_edits"] or c["exact"]<b["exact"]:
            reasons.append(label+": регрессия")
        if label=="quality/mixed_proxy" and c["proxy_edits"]>=b["proxy_edits"]:
            reasons.append(label+": нет улучшения proxy")
    for label in ("quality/all","phonetic_phone/all","phonetic_cv6/all"):
        if label not in metrics or arm not in metrics[label]["metrics"]:
            reasons.append(label+": нет данных")
            continue
        pp = metrics[label]["paired"][arm]
        for k in ("new_false_accepts","new_lexical_noise","new_speech_empty","new_errors","lost_mixed"):
            if pp[k]:
                reasons.append(label+": "+k+"="+str(pp[k]))
    short = metrics.get("quality/short_verbatim",{}).get("metrics",{}).get(arm,{})
    if short.get("p95_ms") is None or short["p95_ms"]>1500:
        reasons.append("quality/short_verbatim: p95 > 1500 мс или нет данных")
    return dict(worth_independent_validation=not reasons,reasons=reasons,product_switch=False)


def export(jobs,identity,out,status):
    rows = [dict(id=j["ref"]["id"],flat=j["flat"],scores={"baseline":j["baseline"]}) for j in jobs]
    models = {}
    for name in CHECKPOINTS:
        path = out/(name+".LOCAL.json")
        models[name] = dict(status=status.get(name,"pending"),n=0)
        if not path.exists():
            continue
        state = get(path)
        if state["fingerprint"]["panel"]!=identity:
            raise ValueError("Чужой журнал")
        models[name].update(n=len(state["rows"]),revision=state["fingerprint"]["revision"],
                            versions=state["fingerprint"]["versions"],cold_ms=state["cold_ms"],
                            peak_mlx_bytes=state["peak_mlx_bytes"],peak_rss_bytes=state["peak_rss_bytes"])
        for r in rows:
            if r["id"] in state["rows"]:
                r["scores"][name] = state["rows"][r["id"]]["score"]
    metrics = aggregate(rows)
    complete = all(m["n"]==len(rows) for m in models.values())
    atomic(out/"share.json",dict(protocol="whisper-human-v1",complete=complete,total=len(rows),
             counts=dict(Counter(j["ref"]["subset"] for j in jobs)),fingerprint=identity,
             models=models,metrics=metrics,screen={a:screen(metrics,a) for a in CHECKPOINTS}
                 if complete else {},per_record=rows,
             limits=["Повторное использование сохранённых панелей, не новая независимая оценка.",
                     "Смешанные proxy/read и сценарии не выдаются за дословную разметку.",
                     "Телефонный Qwen измерен с IPC, Whisper непосредственно; отдельно от quality.",
                     "Только численные метрики, никакого текста/путей/аудио пользователя."]))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--prior",type=Path,default=DEFAULT_PRIOR)
    p.add_argument("--phonetics",type=Path,default=DEFAULT_PANEL)
    p.add_argument("--cv6",type=Path,default=CV6)
    p.add_argument("--output",type=Path,default=OUT)
    p.add_argument("--worker",choices=CHECKPOINTS,help=argparse.SUPPRESS)
    a = p.parse_args()
    prior,phone,cv6 = (x.expanduser().resolve() for x in (a.prior,a.phonetics,a.cv6))
    out = resolve_report_path(a.output)
    if out in (prior,phone,cv6):
        raise ValueError("Нельзя перезаписывать исходные отчёты")
    checked_versions()
    jobs,identity = prepare(prior,phone,cv6)
    out.mkdir(parents=True,exist_ok=True)
    state = out/"run.LOCAL.json"
    if state.exists() and get(state)!=identity:
        raise ValueError("Изменились данные или код; новый --output")
    atomic(state,identity)
    if a.worker:
        run_model(jobs,identity,out,a.worker)
        return
    status = {}
    print("Клипы:",len(jobs),dict(Counter(j["ref"]["subset"] for j in jobs)),flush=True)
    for name in CHECKPOINTS:
        print("START",name,flush=True)
        result = subprocess.run([sys.executable,"-u",str(Path(__file__).resolve()),"--worker",name,
                                 "--prior",str(prior),"--phonetics",str(phone),"--cv6",str(cv6),
                                 "--output",str(out)])
        status[name] = "finished" if result.returncode==0 else f"worker-exit-{result.returncode}"
        export(jobs,identity,out,status)
    print("Для передачи:",out/"share.json",flush=True)


if __name__=="__main__":
    main()
