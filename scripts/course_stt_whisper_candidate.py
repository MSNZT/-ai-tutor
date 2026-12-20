#!/usr/bin/env python3
"""Приёмочный screen одного Whisper Large-v3+prompt на прежних human controls."""
import argparse
from collections import Counter, defaultdict
from pathlib import Path
import resource

import course_stt_whisper_human as prior
from course_stt_groq_synthetic import PROMPTS
from course_stt_groq_local_replay import whisper_snapshot
from course_stt_whisper_codeswitch import SETTINGS, decode_row
from course_stt_quality import atomic, file_sha, get, production_pcm, score, summarize, tokens
from report_paths import REPORTS, resolve_report_path

OUT=REPORTS/"stt-whisper-candidate-v1"
ARM="whisper-large-v3-prompt"


def aggregate(cases):
    groups=defaultdict(list)
    for r in cases:
        for label in prior.group_labels(r["scores"]["baseline"]):
            groups[label].append(r)
    result={}
    for label,rows in groups.items():
        # При недоконченном прогоне сравниваем строго одни ID.
        paired=[r for r in rows if ARM in r["scores"]]
        if not paired:
            continue
        result[label]=dict(
            metrics={arm:summarize([{**r["scores"][arm],"flat":r["flat"]} for r in paired])
                     for arm in ("baseline",ARM)},
            paired={ARM:prior.pairs(paired,ARM)})
        result[label]["metrics"][ARM]["noise_raw_nonempty"]=sum(r["scores"][ARM]["noise_raw_nonempty"] for r in paired)
        result[label]["metrics"][ARM]["noise_punctuation_only"]=sum(r["scores"][ARM]["noise_punctuation_only"] for r in paired)
    return result


def export(out,jobs,state,status):
    cases=[]
    for j in jobs:
        cid=j["ref"]["id"]
        scores={"baseline":j["baseline"]}
        if cid in state["rows"]:
            scores[ARM]=state["rows"][cid]
        cases.append(dict(id=cid,flat=j["flat"],scores=scores))
    m=aggregate(cases)
    complete=len(state["rows"])==len(jobs)
    screen=prior.screen(m,ARM) if complete else dict(worth_independent_validation=False,reasons=["Неполный прогон"],product_switch=False)
    # Отдельно проверяем прежние правильные ответы, даже если итоговый WER
    # компенсирован улучшением на других записях.
    if complete:
        b=m["quality/all"]["metrics"]["baseline"]
        c=m["quality/all"]["metrics"][ARM]
        if c["positive_accept"]<b["positive_accept"]:
            screen["reasons"].append("Меньше правильных учебных ответов")
        if c["outside_pair"]>b["outside_pair"]:
            screen["reasons"].append("Больше ответов для постороннего языка")
        screen["worth_independent_validation"]=not screen["reasons"]
    report=dict(protocol="whisper-single-candidate-v1",status=status,complete=complete,
                total=len(jobs),n=len(state["rows"]),model=state["fingerprint"],
                metrics=m,screen=screen,peak_mlx_bytes=state.get("peak_mlx_bytes"),
                peak_rss_bytes=state.get("peak_rss_bytes"),cold_ms=state.get("cold_ms"),
                per_record=cases,product_switch=False)
    atomic(out/"share.json",report)
    for label in ("quality/all","quality/short_verbatim","quality/mixed_verbatim","quality/mixed_proxy",
                  "quality/intentional_wrong","phonetic_phone/all"):
        if label in m:
            a,b=(m[label]["metrics"][k] for k in ("baseline",ARM))
            print(label,f'WER {a["wer"]} -> {b["wer"]}, точно {a["exact"]} -> {b["exact"]}, '
                  f'proxy WER {a["proxy_wer"]} -> {b["proxy_wer"]}',flush=True)
    print("Для передачи:",out/"share.json",flush=True)


def run(args,out):
    import mlx.core as mx
    import mlx_whisper
    jobs,identity=prior.prepare(args.prior,args.phonetics,args.cv6)
    path,meta=whisper_snapshot()
    settings={**SETTINGS,"initial_prompt":PROMPTS["mixed-prompt"]}
    fingerprint=dict(source=identity,model=meta,settings=settings,
                     preprocessing="production_pcm_without_extra_padding",
                     code=file_sha(Path(__file__)))
    journal=out/"candidate.LOCAL.json"
    state=get(journal) if journal.exists() else dict(fingerprint=fingerprint,rows={})
    if state["fingerprint"]!=fingerprint:
        raise ValueError("Изменены данные, модель или код: укажи новый --output")
    if not set(state["rows"])<=set(identity["selected_ids"]):
        raise ValueError("Неизвестный ID в журнале")
    print("Прежние клипы:",len(jobs),dict(Counter(j["ref"]["subset"] for j in jobs)),flush=True)
    if len(state["rows"])==len(jobs):
        export(out,jobs,state,"finished")
        return
    mx.set_cache_limit(1024**3)

    def decode(audio):
        mx.random.seed(42)
        return mlx_whisper.transcribe(audio,path_or_hf_repo=str(path),**settings)

    status="blocked"
    try:
        # Идентичный промпт и без внешнего паддинга, как в новом read/test.
        first=next(j for j in jobs if not j["flat"])
        pcm,_=production_pcm(prior.pcm_for(first))
        warm=decode_row(pcm,False,decode)
        if warm["error"]:
            raise RuntimeError("Whisper: "+str(warm["error"]))
        state["cold_ms"]=warm["ms"]
        for j in jobs:
            ref=j["ref"]
            cid=ref["id"]
            if cid in state["rows"]:
                continue
            pcm,flat=production_pcm(prior.pcm_for(j))
            row=decode_row(pcm,flat,decode)
            if row["error"]:
                raise RuntimeError("Whisper: "+str(row["error"]))
            row.update(changes=0,gain=1.,pad=0)
            s=score({**ref,"seconds":j["baseline"]["seconds"]},row)
            s["noise_raw_nonempty"]=int(s["noise"] and bool(row["text"]))
            s["noise_punctuation_only"]=int(s["noise"] and bool(row["text"]) and not tokens(row["text"]))
            state["rows"][cid]=s
            state["peak_mlx_bytes"]=max(state.get("peak_mlx_bytes",0),int(mx.get_peak_memory()))
            state["peak_rss_bytes"]=max(state.get("peak_rss_bytes",0),int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss))
            atomic(journal,state)
            if len(state["rows"])%10==0 or len(state["rows"])==len(jobs):
                print(f"Whisper: {len(state['rows'])}/{len(jobs)}",flush=True)
        status="finished"
    finally:
        export(out,jobs,state,status)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prior",type=Path,default=prior.DEFAULT_PRIOR)
    parser.add_argument("--phonetics",type=Path,default=prior.DEFAULT_PANEL)
    parser.add_argument("--cv6",type=Path,default=prior.CV6)
    parser.add_argument("--output",type=Path,default=OUT)
    a=parser.parse_args()
    out=resolve_report_path(a.output)
    if out in {p.expanduser().resolve() for p in (a.prior,a.phonetics,a.cv6)}:
        raise ValueError("Нельзя перезаписывать первичные отчёты")
    out.mkdir(parents=True,exist_ok=True)
    import fcntl
    with (out/"run.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        run(a,out)


if __name__=="__main__":
    main()
