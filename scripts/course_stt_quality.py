#!/usr/bin/env python3
"""Парный, возобновляемый аудит Qwen RU/EN на Mac. Рабочий STT не изменяется.

Декодер получает только PCM и заранее заданный режим. Эталон, целевой ответ,
язык файла и разметка доступны исключительно отбору/метрикам. Один MLX model.
"""
import argparse
from collections import Counter, defaultdict
from contextlib import nullcontext
import hashlib
import importlib.metadata
import json
import math
import os
from pathlib import Path
import re
import resource
import sys
import time
import wave

from course_qwen_mask_audit import tokens, distance, scripts
from course_qwen_runtime import REPO, REVISION, VERSIONS, RATE, MAX_GENERATION_TOKENS, supported_course_script
from course_qwen_smoke import read_audio
from qwen_language_mask import MaskSpec, install_sampler
from report_paths import REPORTS, resolve_report_path

BASE = Path.home() / "ai-tutor-validation"
ROOT = Path(__file__).resolve().parents[1]
SEED = "ru-en-quality-v1-20261219"
# 100ms is the restored runtime. Only the short-input variants alter signal.
RAW = ("neutral", "header", "header-script", "header-pad", "header-pad-level")
POLICIES = ("baseline", "pair-header", "pair-script", "pair-pad", "pair-level")
DIAGNOSTIC = ("forced-en", "forced-ru")
KNOWN = {"english", "russian", "en", "ru"}
MAX_SHORT = 3.5
MAX_AUDIO_SECONDS = 120
DEFAULT_OUT = REPORTS / "stt-quality-v1"

def sha(b): return hashlib.sha256(b).hexdigest()
def get(path): return json.loads(path.read_bytes())
def file_sha(path): return sha(path.read_bytes())

def atomic(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    tmp = path.with_suffix(path.suffix+".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)

def rank(value): return sha((SEED+str(value)).encode())

def valid_id(value):
    return isinstance(value,str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", value) is not None

def checked_audio(root, val):
    root = root.resolve()
    path = (root/val["file"]).resolve()
    # CV6-extra symlinks are deliberately not used: use the original CV6 root.
    if not path.is_relative_to((root/"audio").resolve()) or path.suffix not in (".wav",".npy"):
        raise ValueError("Аудио вне исходного каталога или неизвестный формат")
    if not valid_id(val["id"]) or not re.fullmatch("[a-f0-9]{64}",val["sha256"]):
        raise ValueError("Невалидный ID или хеш")
    return path

def verified_panel(root):
    blind, refs = get(root/"blind.json"), get(root/"references.json")
    by_id = {r["id"]:r for r in refs}
    if not blind or len(blind)!=len(refs) or len(by_id)!=len(refs) or len({r["id"] for r in blind})!=len(refs):
        raise ValueError("Пустая/несогласованная панель: "+str(root))
    for b in blind:
        r = by_id[b["id"]]
        if any(b[k]!=r[k] for k in ("file","sha256","task")):
            raise ValueError("Расхождение слепой очереди и эталона")
    return refs

def choose(rows, n, cap=4):
    """Фиксированная выборка до ASR; равномерно по группам, без выбора по ошибкам."""
    buckets=defaultdict(list)
    for r in sorted(rows,key=lambda x:rank(x["id"])):
        buckets[str(r.get("group") or r["id"])].append(r)
    ordered=sorted(buckets,key=rank)
    out=[]
    for i in range(cap):
        for g in ordered:
            if i<len(buckets[g]):
                out.append(buckets[g][i])
                if len(out)==n:return out
    return out

def make_manifest(old, diagnostic, cv6, prior, extra=()):
    """Старые 145 — настройка, остальное — проверка вне старого масочного аудита.

    Это не тест на полностью новых дикторах: источники использовались для
    сравнения моделей. Known group leakage и prompt/proxy отмечаются отдельно.
    """
    sources=get(prior/"sources.json")
    old_blind=get(prior/"blind.json")
    old_refs=get(prior/"references.json")
    fingerprint=get(prior/"header.json")["fingerprint"]
    if (fingerprint["queue_sha256"]!=file_sha(prior/"blind.json")
            or fingerprint["revision"]!=REVISION or fingerprint["runtime"]!=VERSIONS
            or get(prior/"complete.json")["count"]!=len(old_blind)
            or len(old_blind)!=len(old_refs)):
        raise ValueError("Нет завершённой предыдущей зафиксированной панели")
    by_id={r["id"]:r for r in old_refs}
    if len(by_id)!=len(old_refs) or len({r["id"] for r in old_blind})!=len(old_refs):
        raise ValueError("Повтор ID в старой панели")
    records=[]; used_hash=set();used_ids=set();old_groups=set();quotas=[]
    def add(panel, root, row, subset, label=None, scoring=None):
        h=row["sha256"];rid=row["id"]
        if h in used_hash or rid in used_ids:return False
        path=checked_audio(root,row)
        seconds=float(row["seconds"])
        if not math.isfinite(seconds) or not 0<seconds<=MAX_AUDIO_SECONDS:return False
        used_hash.add(h);used_ids.add(rid)
        ref=row.get("reference")
        kind=scoring or row.get("scoring") or "unscored"
        if kind=="verbatim" and not isinstance(ref,str):raise ValueError("Нет эталона")
        records.append(dict(id=rid, panel=panel, subset=subset, slice=label or row["slice"],
                            path=str(path), sha256=h, seconds=seconds,
                            group=str(row.get("group") or ""),
                            scoring=kind, reference=ref if isinstance(ref,str) else "",
                            target=row.get("target") if isinstance(row.get("target"),str) else "",
                            language=row.get("language","")))
        if subset=="calibration" and row.get("group"):old_groups.add(str(row["group"]))
        return True
    for b in old_blind:
        r=by_id[b["id"]]
        if any(b[k]!=r[k] for k in ("panel","file","sha256")):
            raise ValueError("Старый эталон не соответствует записи")
        source=Path(sources[b["panel"]]["root"])
        if not add(b["panel"],source,r,"calibration"):
            raise ValueError("Дублирование старой панели")
    diagnostic_rows=verified_panel(diagnostic)
    cv_rows=verified_panel(cv6)
    def pick(panel, root, rows, label, n, *, scoring=None, cap=5):
        allowed=[r for r in rows if r["id"] not in used_ids and r["sha256"] not in used_hash
                 and 0<float(r["seconds"])<=120]
        # При наличии групп не смешиваем группы настройки и проверки.
        eligible=[r for r in allowed if not r.get("group") or str(r["group"]) not in old_groups]
        unique={}
        for r in sorted(eligible,key=lambda x:rank(x["id"])):unique.setdefault(r["sha256"],r)
        chosen=choose(list(unique.values()),n,cap)
        total=sum(add(panel,root,r,"holdout",label,scoring) for r in chosen)
        quotas.append({"slice":label,"desired":n,"eligible":len(eligible),"selected":total,
                       "excluded_calibration_group":len(allowed)-len(eligible)})
    for label,n in (("short_isolated_en",48),("short_natural_en",30),
                    ("accented_conversation_en",18),("difficult_conversation_en",10),
                    ("learner_spontaneous_en_nc",16),("mixed_natural_proxy_nc",22),
                    ("mixed_read_nc",20),("personal_short_en",6),("personal_contrasts",7),
                    ("personal_mixed",10),("personal_sentences_en",8)):
        pick("diagnostic",diagnostic,[r for r in diagnostic_rows if r.get("slice")==label],label,n)
    for lang in ("en","ru"):
        for label,n,lo,hi in (("short",24,0,5),("medium",12,5,20),("long",8,20,120)):
            pick("cv6",cv6,[r for r in cv_rows if r["language"]==lang and lo<float(r["seconds"])<=hi],
                 f"cv6_{label}_{lang}",n,scoring="verbatim")
    # Испанский исключительно OOD-контроль, не часть курса или обучения.
    # Оригинальная панель содержит испанский и фон. Не выдаём маску за LID:
    # если она перепишет испанский латиницей, отдельно покажем это в отчёте.
    raw=get(old/"panels"/"final.json")
    for r in raw:
        if r.get("category") in ("es","noise_control") and "seconds" not in r:
            with wave.open(str(checked_audio(old/"panels",r)),"rb") as wav:
                r["seconds"]=wav.getnframes()/wav.getframerate()
    # Отдельные неизрасходованные короткие контроли из первоначальной
    # primary/final; не использовать speech prompts или NC как verbatim.
    for r in raw:
        if r.get("category")=="short" and "seconds" not in r:
            with wave.open(str(checked_audio(old/"panels",r)),"rb") as wav:
                r["seconds"]=wav.getnframes()/wav.getframerate()
    short_old=[r for r in raw if r.get("category")=="short" and r.get("reference_kind")=="verbatim"]
    pick("old_primary",old/"panels",[r for r in short_old if r.get("source")=="speech_commands"],
         "initial_short_en",64,scoring="verbatim")
    pick("old_primary",old/"panels",[r for r in short_old if r.get("source")=="fsdd"],
         "digits_en",20,scoring="verbatim")
    pick("old_primary",old/"panels", [r for r in raw if r.get("category")=="es"],"outside_es",30,scoring="outside",cap=5)
    pick("old_primary",old/"panels", [r for r in raw if r.get("category")=="noise_control"],"noise",16,scoring="noise",cap=16)
    # Дополнительная ручная панель (реальные короткие ответы). Никаких prompt
    # в качестве истины: оператор заранее подтверждает фактическую речь.
    for root in extra:
        for r in verified_panel(root):
            if r.get("scoring") not in ("verbatim","noise","outside"):raise ValueError("Нужна проверенная разметка дополнительной панели")
            if not add("live",root,r,"live",r.get("slice","live"),r["scoring"]):
                raise ValueError("Дубликат/некорректная дополнительная запись")
    if not any(r["subset"]=="holdout" for r in records):raise ValueError("Панель проверки пуста")
    records.sort(key=lambda r:(("calibration","holdout","live").index(r["subset"]),rank(r["id"])))
    return {"protocol":SEED,"records":records,"coverage":quotas,
            "limits":["Новая выборка относительно масочного аудита, не относительно всех сравнений моделей.",
                      "Разделение по известным группам источников, не гарантия отсутствия общих дикторов.",
                      "Прокси и сценарные записи не являются дословной человеческой разметкой.",
                      "Нет автоматического статуса готовности рабочего STT."]}

def production_pcm(audio):
    import numpy as np
    # Тот же float -> i16 -> float переход, что QwenSTT.recognize().
    pcm=(np.clip(audio,-1.,1.)*32767).astype("<i2")
    return pcm.astype(np.float32)/32768.,bool(pcm.min()==pcm.max())

def signal_metrics(audio):
    import numpy as np
    frames=np.pad(audio,(0,(-len(audio))%320)).reshape(-1,320)
    rms=np.sqrt(np.mean(frames**2,axis=1))
    peak=float(np.max(np.abs(audio)))
    return {"seconds":round(len(audio)/RATE,5),"peak":peak,
            "rms_p85":float(np.quantile(rms,.85)),
            "clipped_pct":float(np.mean(np.abs(audio)>=.999)*100),
            "head_rms":float(np.sqrt(np.mean(audio[:min(1600,len(audio))]**2))),
            "tail_rms":float(np.sqrt(np.mean(audio[-min(1600,len(audio)):]**2)))}

def prepare_audio(audio, arm, sig):
    import numpy as np
    pad=1600
    gain=1.
    short=len(audio)<=RATE*MAX_SHORT
    if short and arm in ("header-pad","header-pad-level"):
        pad=4800
    if short and arm=="header-pad-level":
        rms,peak=sig["rms_p85"],sig["peak"]
        # Не растягиваем, не обрезаем начало/хвост, не поднимаем громкость
        # нормальных сигналов. Данный вариант экспериментальный: шум тоже
        # может усилиться; реальные noise controls обязательны.
        if 0<rms<.015 and peak>0:gain=max(1.,min(3.,.05/rms,.95/peak))
    return np.pad((audio*gain).astype(np.float32,copy=False),(pad,pad)),gain,pad

def decode_arms(audio, decode, *, forced=False, rotate=0):
    """Callback receives ONLY signal, mode and fixed kwargs. No rows/labels."""
    pcm,flat=production_pcm(audio)
    sig=signal_metrics(pcm)
    arms=RAW+ (DIAGNOSTIC if forced and sig["seconds"]<=MAX_SHORT else ())
    rows={}
    offset=rotate%len(arms)
    for arm in arms[offset:]+arms[:offset]:
        # Longer utterances use the same header pass; no redundant generation.
        if sig["seconds"]>MAX_SHORT and arm in ("header-pad","header-pad-level"):continue
        if flat:
            rows[arm]={"text":"","language":None,"ms":0.0,"error":None,"changes":0,"gain":1.,"pad":0}
            continue
        started=time.perf_counter()
        padded,gain,pad=prepare_audio(pcm,arm,sig)
        try:
            text,lang,changes=decode(padded,arm)
            if not isinstance(text,str) or len(text)>16000 or "\x00" in text:
                raise ValueError("Некорректный ответ ASR")
            rows[arm]={"text":text.strip(),"language":lang if isinstance(lang,str) else None,
                       "error":None,"changes":int(changes)}
        except Exception as exc:
            rows[arm]={"text":"","language":None,"error":type(exc).__name__,"changes":0}
        rows[arm].update(ms=round((time.perf_counter()-started)*1000,3),gain=float(gain),pad=pad)
    if sig["seconds"]>MAX_SHORT:
        for arm in ("header-pad","header-pad-level"):rows[arm]=dict(rows["header"])
    return rows,sig,flat

def supported(text):
    return "\ufffd" not in text and supported_course_script(text)

def effective(row):
    """Без лексической автокоррекции, сравнения с эталоном и перевода."""
    return "" if row["error"] or not supported(row["text"]) else row["text"]

def policy_rows(rows):
    neutral=rows["neutral"]; masked=rows["header-script"]
    # Базовая политика до 9a8792a: повтор только при чужой письменности;
    # точно тот же исходный предикат, не новый фильтр тега.
    retry=bool(not neutral["error"] and neutral["text"] and not supported_course_script(neutral["text"]))
    recovered=retry and not masked["error"] and bool(masked["text"]) and supported_course_script(masked["text"])
    baseline=dict(masked if recovered else neutral)
    # Базовая модель допускала Unicode replacement, поэтому не выдаём более
    # строгую обработку кандидата за восстановленный runtime.
    baseline["output"]=baseline["text"] if not baseline["error"] and supported_course_script(baseline["text"]) else ""
    if retry:
        baseline["ms"]=round(neutral["ms"]+masked["ms"],3)
        baseline["error"]=masked["error"] if not recovered and masked["error"] else baseline["error"]
    baseline["retry"]=int(retry)
    result={"baseline":baseline}
    for name,arm in zip(POLICIES[1:],RAW[1:]):
        row=dict(rows[arm]);row["output"]=effective(row);row["retry"]=0;result[name]=row
    for name in DIAGNOSTIC:
        if name in rows:result[name]={**rows[name],"output":effective(rows[name]),"retry":0}
    return result

def score(ref, row):
    hyp=row["output"]; kind=ref["scoring"]; digit=ref["slice"]=="digits_en"
    a,b=tokens(ref["reference"],digit),tokens(hyp,digit)
    target=tokens(ref["target"],digit)
    raw=row["text"]
    supported_speech=kind=="verbatim" and bool(a)
    label=str(row["language"] or "").casefold()
    mixed=scripts(ref["reference"])=={"LATIN","CYRILLIC"}
    pos=supported_speech and bool(target) and a==target
    neg=supported_speech and bool(target) and a!=target
    # Exact for prompts is separate, never a gate for real-word accuracy.
    exact_kind=kind in ("verbatim","proxy","prompt") and bool(a)
    scored_kind=kind in ("verbatim","proxy") and bool(a)
    return dict(id=ref["id"],subset=ref["subset"],slice=ref["slice"],kind=kind,
                seconds=ref["seconds"], ms=row["ms"], retry=row["retry"],
                error=bool(row["error"]), error_type=row["error"],
                empty=not bool(b), foreign_script=not supported(raw),
                predicted_label=label if label in KNOWN or label in ("","none") else "other", pair_label=label in KNOWN,
                header_changes=row["changes"], gain=row["gain"], pad=row["pad"],
                words=len(a) if supported_speech else 0,
                edits=distance(a,b) if supported_speech else 0,
                chars=len("".join(a)) if supported_speech else 0,
                char_edits=distance("".join(a),"".join(b)) if supported_speech else 0,
                exact_n=int(supported_speech),exact=int(supported_speech and a==b),
                proxy_words=len(a) if kind=="proxy" and scored_kind else 0,
                proxy_edits=distance(a,b) if kind=="proxy" and scored_kind else 0,
                prompt_n=int(kind=="prompt" and exact_kind),
                prompt_match=int(kind=="prompt" and exact_kind and a==b),
                positive=int(pos),positive_accept=int(pos and a==b),
                negative=int(neg),false_accept=int(neg and target==b),
                noise=int(kind=="noise"),noise_output=int(kind=="noise" and bool(tokens(raw))),
                outside=int(kind=="outside"),outside_pair=int(kind=="outside" and bool(b) and label in KNOWN),
                outside_nonempty=int(kind=="outside" and bool(b)),
                outside_changed=int(kind=="outside" and bool(b) and a!=b),
                mixed=int(mixed and kind in ("verbatim","proxy")),
                mixed_retained=int(mixed and kind in ("verbatim","proxy") and scripts(hyp)=={"LATIN","CYRILLIC"}))

def summarize(rows):
    def total(k):return sum(r[k] for r in rows)
    def pct(a,b):return round(total(a)*100/total(b),2) if total(b) else None
    ms=sorted(r["ms"] for r in rows if not r.get("flat"))
    def quant(p):return ms[max(0,math.ceil(len(ms)*p)-1)] if ms else None
    names=("words","edits","chars","char_edits","exact_n","exact","positive","positive_accept",
           "negative","false_accept","noise","noise_output","outside","outside_pair","outside_nonempty",
           "outside_changed","mixed","mixed_retained","empty","error","foreign_script","retry",
           "prompt_n","prompt_match","proxy_words","proxy_edits")
    return dict(n=len(rows),**{k:total(k) for k in names},
                wer=pct("edits","words"),cer=pct("char_edits","chars"),exact_pct=pct("exact","exact_n"),
                proxy_wer=pct("proxy_edits","proxy_words"),p50_ms=quant(.5),p95_ms=quant(.95))

def aggregate(cases):
    groups=defaultdict(list); by_id={}
    for c in cases:
        for arm,row in c["scores"].items():
            row={**row,"flat":c["flat"]}
            groups[(row["subset"],"all",arm)].append(row)
            groups[(row["subset"],row["slice"],arm)].append(row)
            if row["seconds"]<=MAX_SHORT:
                groups[(row["subset"],"short_verbatim",arm)].extend([row] if row["kind"]=="verbatim" else [])
            by_id[(row["id"],arm)]=row
    out=defaultdict(lambda:defaultdict(dict))
    for (subset,label,arm),rs in groups.items():
        if rs:out[subset][label][arm]=summarize(rs)
    paired={}
    for subset in ("calibration","holdout","live"):
        base={i:r for (i,a),r in by_id.items() if a=="baseline" and r["subset"]==subset}
        if not base:continue
        paired[subset]={}
        for arm in POLICIES[1:]:
            p=[(r,by_id[(i,arm)]) for i,r in base.items()]
            paired[subset][arm]={
                "exact_gains":sum(not a["exact"] and b["exact"] for a,b in p),
                "exact_losses":sum(a["exact"] and not b["exact"] for a,b in p),
                "new_false_accepts":sum(not a["false_accept"] and b["false_accept"] for a,b in p),
                "new_noise_outputs":sum(not a["noise_output"] and b["noise_output"] for a,b in p),
                "new_empty":sum(not a["empty"] and b["empty"] for a,b in p),
                "new_technical_errors":sum(not a["error"] and b["error"] for a,b in p),
                "new_outside_pair":sum(not a["outside_pair"] and b["outside_pair"] for a,b in p),
                "lost_mixed":sum(a["mixed_retained"] and not b["mixed_retained"] for a,b in p)}
    return {k:dict(v) for k,v in out.items()},paired

def recommendation(metrics,paired):
    """Выбираем одну гипотезу ТОЛЬКО по calibration, до просмотра holdout.
    Продукт не переключается. Holdout — отдельная проверка регрессии.
    """
    all_cal=metrics.get("calibration",{}).get("all",{})
    short=metrics.get("calibration",{}).get("short_verbatim",{})
    if not short or "baseline" not in all_cal:return {"candidate":None,"reason":"Нет дословных коротких контролей."}
    base=short["baseline"]
    opts=[]
    for arm in POLICIES[1:]:
        p=paired["calibration"][arm]; item=short[arm]
        if any(p[k] for k in ("new_false_accepts","new_noise_outputs","new_technical_errors","lost_mixed")):continue
        if item["exact"]<=base["exact"]:continue
        # Even a better short slice cannot buy a regression in aggregate WER.
        if all_cal[arm]["wer"] is None or all_cal["baseline"]["wer"] is None or all_cal[arm]["wer"]>all_cal["baseline"]["wer"]:continue
        opts.append((arm,item["exact"],all_cal[arm]["wer"],item["p95_ms"]))
    if not opts:return {"candidate":None,"reason":"Нет кандидата с приростом короткой речи без регрессий на настройке."}
    arm=sorted(opts,key=lambda x:(-x[1],x[2],x[3],POLICIES.index(x[0])))[0][0]
    return {"candidate":arm,"reason":"Выбран только по calibration; holdout не участвовал."}

def gates(metrics,paired,arm):
    if arm is None:return {"status":"no_candidate","failed":["Нет кандидата настройки"],"product_switch":False}
    hold=metrics.get("holdout",{})
    h=hold.get("all",{}); short=hold.get("short_verbatim",{})
    fails=[]
    if not h or not short:return {"status":"insufficient","failed":["Нет контрольной панели"],"product_switch":False}
    p=paired["holdout"][arm]; row=h[arm]; bas=h["baseline"]; sr=short[arm]
    if sr["exact_n"]<100:fails.append("Менее 100 дословных коротких контролей")
    if sr["exact_pct"] is None or sr["exact_pct"]<98:fails.append("Точность короткой речи <98%")
    if row["negative"]<20:fails.append("Менее 20 размеченных неверных ответов")
    elif row["false_accept"]/row["negative"]>.05:fails.append("Отклонение неверных ответов <95%")
    if row["noise"]<12:fails.append("Менее 12 неречевых контролей")
    if row["noise_output"]:fails.append("Транскрипции на неречевых контролях")
    if row["error"]:fails.append("Технические ошибки декодирования в кандидате")
    if row["outside"]<20:fails.append("Менее 20 чужих языковых контролей")
    if p["new_outside_pair"]:fails.append("Новые чужие записи с тегом RU/EN и непустым текстом")
    for k in ("new_false_accepts","new_noise_outputs","new_empty","new_technical_errors","lost_mixed"):
        if p[k]:fails.append("Парная регрессия: "+k)
    if row["wer"] is None or bas["wer"] is None or row["wer"]>bas["wer"]:fails.append("Регрессия общего WER")
    # Averages on EN cannot conceal a RU or code-switching regression.
    for language in ("en","ru"):
        labels=[v for k,v in hold.items() if k.startswith("cv6_") and k.endswith("_"+language)]
        n=sum(x["baseline"]["words"] for x in labels)
        if not n:fails.append("Нет дословной CV6 "+language);continue
        if sum(x[arm]["edits"] for x in labels)>sum(x["baseline"]["edits"] for x in labels):
            fails.append("Регрессия CV6 "+language)
    for key in ("mixed_natural_proxy_nc","mixed_read_nc"):
        xs=hold.get(key,{})
        if xs and xs[arm]["proxy_edits"]>xs["baseline"]["proxy_edits"]:fails.append("Регрессия proxy "+key)
    if sr["p95_ms"] is None or sr["p95_ms"]>1000:fails.append("p95 короткой речи >1000 мс (без IPC)")
    live=metrics.get("live",{}).get("short_verbatim",{})
    if not live or live[arm]["exact_n"]<20:fails.append("Нет отдельной проверенной живой короткой панели")
    elif live[arm]["exact_pct"]<98:fails.append("Живая короткая речь <98%")
    if "live" in paired:
        for k in ("new_false_accepts","new_noise_outputs","new_empty","new_technical_errors","lost_mixed"):
            if paired["live"][arm][k]:fails.append("Живая парная регрессия: "+k)
        live_all=metrics["live"]["all"][arm]
        if live_all["false_accept"]:fails.append("Ложное принятие намеренной ошибки вживую")
        if live_all["noise_output"]:fails.append("Транскрипция живого шума")
    return {"status":"candidate_passed_offline" if not fails else "not_accepted",
            "failed":fails,"product_switch":False,
            "remaining":"Живая проверка на телефоне через рабочий тракт и ручное решение; отчёт никогда не меняет режим."}

def load_decoder():
    os.environ.update(HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1",HF_HUB_DISABLE_TELEMETRY="1",HF_HUB_DISABLE_IMPLICIT_TOKEN="1")
    versions={k:importlib.metadata.version(k) for k in VERSIONS}
    if versions!=VERSIONS:raise RuntimeError("Нужны закреплённые версии "+str(VERSIONS))
    import mlx.core as mx
    from mlx_audio.stt.utils import load_model
    from huggingface_hub import snapshot_download
    started=time.perf_counter()
    path=Path(snapshot_download(REPO,revision=REVISION,local_files_only=True))
    if path.name!=REVISION:raise RuntimeError("Не совпадает ревизия Qwen")
    model=load_model(str(path))
    load_ms=round((time.perf_counter()-started)*1000)
    started=time.perf_counter()
    spec=MaskSpec(model._tokenizer,model._eos_token_ids())
    cache={}
    meta={"model":REPO,"revision":REVISION,"versions":versions,"load_ms":load_ms,
          "mask_ms":round((time.perf_counter()-started)*1000),"model_loads":1}
    def decode(audio,arm):
        kwargs=dict(language=None,temperature=0.,top_p=1.,top_k=0,max_tokens=MAX_GENERATION_TOKENS,verbose=False)
        if arm in DIAGNOSTIC:kwargs["language"]="English" if arm=="forced-en" else "Russian"
        mx.random.seed(42)
        masked=arm not in ("neutral",*DIAGNOSTIC)
        hook=install_sampler(model,mx,spec,"header-script" if arm=="header-script" else "header",cache) if masked else nullcontext([])
        with hook as samplers:result=model.generate(audio,**kwargs)
        return result.text,getattr(result,"language",None),sum(s.header_changed for s in samplers)
    def usage():
        return {"mlx_peak_bytes":int(mx.get_peak_memory()),"rss_peak_bytes":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}
    return decode,meta,usage

def run(args):
    out=resolve_report_path(args.output)
    manifest=make_manifest(args.old,args.diagnostic,args.cv6,args.prior,args.live)
    out.mkdir(parents=True,exist_ok=True)
    fingerprint={"manifest_sha":sha(json.dumps(manifest,sort_keys=True,ensure_ascii=False).encode()),
                 "code":{p.name:file_sha(p) for p in (Path(__file__),Path(__file__).with_name("qwen_language_mask.py"),
                         Path(__file__).with_name("course_qwen_runtime.py"),Path(__file__).with_name("course_qwen_mask_audit.py"),Path(__file__).with_name("course_qwen_smoke.py"))},
                 "forced_diagnostics":args.forced,"local_text":args.local_text,"revision":REVISION}
    state=out/"fingerprint.json"
    if state.exists() and get(state)!=fingerprint:
        raise ValueError("Изменились панель, код или режим. Используй другой --output.")
    if not state.exists():atomic(state,fingerprint)
    atomic(out/"manifest.LOCAL.json",manifest) # ссылки на аудио и эталоны, не отправлять
    print("Панель:",dict(Counter(r["subset"] for r in manifest["records"])),flush=True)
    print("Покрытие:",manifest["coverage"],flush=True)
    if args.prepare_only:return
    # Read each file again before decode. Preflight all WAV/NPY hashes,
    # including resumed rows; avoid loading any model on invalid inputs.
    for r in manifest["records"]:
        read_audio(Path(r["path"]),r["sha256"])
    journal=out/"records"
    cases=[];pending=[]
    for index,r in enumerate(manifest["records"]):
        path=journal/(r["id"]+".json")
        if path.exists():
            c=get(path)
            if c["id"]!=r["id"] or c["sha256"]!=r["sha256"] or c["fingerprint"]!=fingerprint:
                raise ValueError("Несовместимая запись возобновления")
            expected=set(POLICIES)|(set(DIAGNOSTIC) if args.forced and c["signal"]["seconds"]<=MAX_SHORT else set())
            if set(c["scores"])!=expected:raise ValueError("Неполная запись возобновления")
            cases.append(c)
        else:pending.append((index,r,path))
    meta={"model":REPO,"revision":REVISION,"versions":VERSIONS,"model_loads":0}
    if pending:
        decode,meta,usage=load_decoder()
        print("Одна модель:",meta,flush=True)
        for index,r,path in pending:
            x=read_audio(Path(r["path"]),r["sha256"])
            raw,sig,flat=decode_arms(x,decode,forced=args.forced,rotate=index)
            rows=policy_rows(raw)
            c=dict(id=r["id"],sha256=r["sha256"],fingerprint=fingerprint,signal=sig,flat=flat,
                   scores={arm:score({**r,"seconds":sig["seconds"]},row) for arm,row in rows.items()})
            if args.local_text:
                # Полностью отдельный файл, не попадает в share.json.
                atomic(out/"transcripts.LOCAL"/(r["id"]+".json"),
                       {"id":r["id"],"reference":r["reference"],"rows":rows})
            atomic(path,c);cases.append(c)
            if len(cases)%10==0 or len(cases)==len(manifest["records"]):
                print(f"STT: {len(cases)}/{len(manifest['records'])}",flush=True)
        meta.update(usage())
    metrics,paired=aggregate(cases)
    candidate=recommendation(metrics,paired)
    verdict=gates(metrics,paired,candidate["candidate"])
    report={"meta":meta,"fingerprint":fingerprint,"counts":dict(Counter(r["subset"] for r in manifest["records"])),
            "coverage":manifest["coverage"],"limits":manifest["limits"],
            "metrics":metrics,"paired":paired,"candidate":candidate,"verdict":verdict,
            # Share only minimal numerical evidence, no local paths, speech/audio or refs.
            "per_record":[{"id":c["id"],"signal":c["signal"],"flat":c["flat"],"scores":c["scores"]} for c in cases]}
    atomic(out/"share.json",report)
    print(json.dumps({"candidate":candidate,"verdict":verdict},ensure_ascii=False,indent=2),flush=True)
    print("Отчёт для передачи:",out/"share.json",flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--prior",type=Path,default=BASE/"stt-qwen-policy-v1")
    p.add_argument("--diagnostic",type=Path,default=BASE/"stt-finalists-v1/diagnostic")
    p.add_argument("--cv6",type=Path,default=BASE/"stt-cv6-ru-en")
    p.add_argument("--old",type=Path,default=BASE/"stt-human-pilot/.stt-code-switching-assets")
    p.add_argument("--live",type=Path,action="append",default=[])
    p.add_argument("--output",type=Path,default=DEFAULT_OUT)
    p.add_argument("--prepare-only",action="store_true")
    p.add_argument("--forced",action="store_true",help="Дополнительные EN/RU проходы только для диагностики причины коротких ошибок; не кандидаты продукта.")
    p.add_argument("--local-text",action="store_true",help="Сохранить эталоны и гипотезы только локально; не отправлять этот каталог.")
    a=p.parse_args()
    try:run(a)
    except (ValueError,RuntimeError,OSError) as exc:
        print("Аудит остановлен:",type(exc).__name__,str(exc)[:240],file=sys.stderr);return 2
    return 0
if __name__=="__main__":raise SystemExit(main())
