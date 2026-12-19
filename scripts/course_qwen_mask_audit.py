#!/usr/bin/env python3
"""Парный тест маски RU/EN на прежних 145 записях, без загрузки моделей.

Аудио и эталоны не покидают Mac. Одна модель, штатный generate,
тот же PCM и порядок декодирования; эталоны читаются только после ASR.
"""
import argparse
from collections import defaultdict
import hashlib
import importlib.metadata
import json
import math
import os
from pathlib import Path
import re
import resource
import sys
import tempfile
import time
import unicodedata

from course_qwen_runtime import (REPO, REVISION, VERSIONS, RATE,
                                 MAX_GENERATION_TOKENS, supported_course_script)
from course_qwen_smoke import read_audio
from qwen_language_mask import MaskSpec, install_sampler, resolve_sampler_hook
from report_paths import new_report_path, resolve_report_path

ARMS = ("neutral", "header", "header-script")
SELECTIVE = ("selective-header", "selective-header-script")
DEFAULT_ROOT = Path.home() / "ai-tutor-validation/stt-qwen-policy-v1"


def read_json(path):
    return json.loads(path.read_bytes())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tokens(text, digits=False):
    chars = unicodedata.normalize("NFKC", text or "").casefold().replace("ё", "е").replace("’", "'")
    words = re.findall(r"[^\W_]+(?:'[^\W_]+)*", chars, re.UNICODE)
    if digits:
        names = dict(zip("0123456789", "zero one two three four five six seven eight nine".split()))
        words = [names.get(w, w) for w in words]
    return words


def distance(a, b):
    row = list(range(len(b)+1))
    for i, x in enumerate(a, 1):
        next_row = [i]
        for j, y in enumerate(b, 1):
            next_row.append(min(next_row[-1]+1, row[j]+1, row[j-1]+(x != y)))
        row = next_row
    return row[-1]


def scripts(text):
    return {s for ch in text for s in ("LATIN", "CYRILLIC")
            if unicodedata.category(ch).startswith("L") and unicodedata.name(ch, "").startswith(s+" ")}


def load_queue(root):
    header = read_json(root/"header.json")["fingerprint"]
    queue = read_json(root/"blind.json")
    if (header["queue_sha256"] != digest(root/"blind.json") or header["revision"] != REVISION
            or header["runtime"] != VERSIONS or read_json(root/"complete.json")["count"] != len(queue)):
        raise ValueError("Исходный аудит не совпадает с закреплённой моделью или не завершён")
    sources = read_json(root/"sources.json")
    ids = set()
    prepared = []
    for item in queue:
        if set(item) != {"id", "panel", "file", "sha256", "context_mode"}:
            raise ValueError("Некорректная запись слепой выборки")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", item["id"]) or item["id"] in ids:
            raise ValueError("Некорректный ID")
        ids.add(item["id"])
        source = Path(sources[item["panel"]]["root"]).resolve()
        path = (source/item["file"]).resolve()
        if not path.is_relative_to(source/"audio"):
            raise ValueError("Аудио находится вне зафиксированной выборки")
        prepared.append((item, read_audio(path, item["sha256"])))
    if not prepared:
        raise ValueError("Пустая выборка")
    return prepared


def run_model(root, prepared, *, emit=print):
    import numpy as np
    # Не используем токены доступа, DeepSeek, другие модели или загрузки.
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                      HF_HUB_DISABLE_TELEMETRY="1", HF_HUB_DISABLE_IMPLICIT_TOKEN="1")
    versions = {name: importlib.metadata.version(name) for name in VERSIONS}
    if versions != VERSIONS:
        raise RuntimeError(f"Нужны закреплённые версии: {VERSIONS}, установлены {versions}")
    import mlx.core as mx
    from mlx_audio.stt.utils import load_model
    from huggingface_hub import snapshot_download
    path = Path(snapshot_download(REPO, revision=REVISION, local_files_only=True))
    if path.name != REVISION:
        raise RuntimeError("Ревизия модели не совпадает")
    start = time.perf_counter()
    model = load_model(str(path))
    load_ms = round((time.perf_counter()-start)*1000)
    _, hook_class, _, _ = resolve_sampler_hook(model)
    hook_name = f"{hook_class.__module__}.{hook_class.__name__}.stream_generate"
    emit(f"Декодирование: {type(model).__name__} → {hook_name}")
    start = time.perf_counter()
    spec = MaskSpec(model._tokenizer, model._eos_token_ids())
    mask_ms = round((time.perf_counter()-start)*1000)
    cache = {}
    emit(f"Модель загружена один раз ({load_ms} мс), маска {len(spec.body)} токенов ({mask_ms} мс)")
    rows = []
    # Циклический порядок снижает перекос прогрева; порядок не зависит от ответа.
    for i, (item, audio) in enumerate(prepared):
        pcm = (np.clip(audio, -1, 1)*32767).astype("<i2")
        flat = bool(len(pcm) < 2 or pcm.min() == pcm.max())
        padded = np.pad(pcm.astype(np.float32)/32768., (1600, 1600))
        order = ARMS[i%len(ARMS):] + ARMS[:i%len(ARMS)]
        for arm in order:
            start = time.perf_counter()
            kwargs = dict(language=None, temperature=0., top_p=1., top_k=0,
                          max_tokens=MAX_GENERATION_TOKENS, verbose=False)
            changes = 0
            if flat:
                text, lang = "", None
            else:
                mx.random.seed(42)
                if arm == "neutral":
                    result = model.generate(padded, **kwargs)
                else:
                    with install_sampler(model, mx, spec, arm, cache) as samplers:
                        result = model.generate(padded, **kwargs)
                    changes = sum(s.header_changed for s in samplers)
                text = result.text
                lang = getattr(result, "language", None)
                if not isinstance(text, str) or "\x00" in text:
                    raise RuntimeError("Невалидный ответ модели")
            rows.append(dict(id=item["id"], arm=arm, text=text.strip(), lang=lang,
                             header_changes=changes, flat=flat, cold=i==0,
                             ms=round((time.perf_counter()-start)*1000, 2)))
        if i == 0 or (i+1)%10 == 0 or i+1 == len(prepared):
            emit(f"Маска Qwen: {i+1}/{len(prepared)}")
    meta = dict(revision=REVISION, versions=versions, queue_sha256=digest(root/"blind.json"),
                load_ms=load_ms, mask_build_ms=mask_ms, allowed_tokens=len(spec.body),
                languages=list(spec.languages), mlx_peak_bytes=int(mx.get_peak_memory()),
                rss_peak_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                model_loads=1, sampler_hook=hook_name)
    return rows, meta


def selective_rows(rows):
    """Имитируем резервную попытку только после чужой письменности.

    Никаких дополнительных декодирований, выбора по эталону или ретрая
    тишины. Задержка включает обе попытки. Это не включённый fallback:
    его результат остаётся кандидатом до независимой приёмки.
    """
    pairs = {(r["id"], r["arm"]): r for r in rows}
    out = []
    for neutral in (r for r in rows if r["arm"] == "neutral"):
        retry = bool(neutral["text"] and not supported_course_script(neutral["text"]))
        for mode, arm in zip(ARMS[1:], SELECTIVE):
            candidate = pairs[(neutral["id"], mode)] if retry else neutral
            out.append({**candidate, "arm":arm, "retried":int(retry),
                        "ms":neutral["ms"]+candidate["ms"] if retry else neutral["ms"],
                        "cold":neutral["cold"]})
    return out


def score(ref, row):
    # Считаем реальный продукт: неприемлемая письменность -> пустой ответ.
    raw = row["text"]
    foreign = not supported_course_script(raw)
    text = "" if foreign else raw
    digit = ref["slice"] == "digits_en"
    a, b = tokens(ref.get("reference"), digit), tokens(text, digit)
    target = tokens(ref.get("target"), digit) if isinstance(ref.get("target"), str) else []
    positive, negative = bool(target and target == a), bool(target and target != a)
    noise = ref["scoring"] == "noise"
    scored = ref["scoring"] in ("verbatim", "proxy") and bool(a)
    exact_n = bool(a) and ref["scoring"] in ("verbatim", "proxy", "prompt")
    mixed = scripts(ref.get("reference") or "") == {"LATIN", "CYRILLIC"}
    return dict(id=row["id"], slice=ref["slice"], arm=row["arm"], ms=row["ms"],
                cold=bool(row["cold"]), flat=bool(row["flat"]),
                header_changes=row["header_changes"], retried=row.get("retried",0), foreign=int(foreign),
                empty=int(not b), word_n=len(a) if scored else 0,
                word_edits=distance(a,b) if scored else 0,
                char_n=len("".join(a)) if scored else 0,
                char_edits=distance("".join(a),"".join(b)) if scored else 0,
                exact_n=int(exact_n), exact=int(exact_n and a==b),
                target_pos=int(positive), target_pos_accept=int(positive and a==b),
                target_neg=int(negative), target_neg_false_accept=int(negative and target==b),
                noise=int(noise), noise_hallucination=int(noise and bool(tokens(raw))),
                mixed=int(mixed), both_scripts=int(mixed and scripts(text)=={"LATIN","CYRILLIC"}))


def summarize(rows):
    def total(k): return sum(r[k] for r in rows)
    def pct(a,b): return round(100*total(a)/total(b), 2) if total(b) else None
    ms = sorted(r["ms"] for r in rows if not r["cold"] and not r["flat"])
    def quantile(p): return ms[max(0, math.ceil(len(ms)*p)-1)] if ms else None
    counts = ("foreign","empty","retried","word_n","exact_n","exact","target_pos","target_pos_accept",
              "target_neg","target_neg_false_accept","noise","noise_hallucination","mixed","both_scripts")
    return dict(n=len(rows), **{k:total(k) for k in counts},
                wer_pct=pct("word_edits","word_n"), cer_pct=pct("char_edits","char_n"),
                p50_ms=quantile(.5), p95_ms=quantile(.95))


def report(root, prepared, rows, meta):
    refs = read_json(root/"references.json")
    byid = {r["id"]:r for r in refs}
    expected = {item["id"] for item,_ in prepared}
    if len(refs)!=len(byid) or expected!=set(byid):
        raise ValueError("Эталоны не совпадают со слепой выборкой")
    for item,_ in prepared:
        if any(item[k]!=byid[item["id"]][k] for k in ("panel","file","sha256")):
            raise ValueError("Эталон и аудио не совпадают")
    by_pair = {(r["id"],r["arm"]):r for r in rows}
    if len(rows)!=len(by_pair) or set(by_pair)!={(i,a) for i in expected for a in ARMS}:
        raise ValueError("Парный прогон не завершён")
    scored = [score(byid[r["id"]],r) for r in (*rows,*selective_rows(rows))]
    groups = defaultdict(list)
    for r in scored:
        groups[("all",r["arm"])].append(r)
        groups[(r["slice"],r["arm"])].append(r)
    metrics = defaultdict(dict)
    for (group, arm), records in sorted(groups.items()):
        metrics[group][arm] = summarize(records)
    pairs = {}
    for arm in (*ARMS[1:],*SELECTIVE):
        base = {r["id"]:r for r in scored if r["arm"]=="neutral"}
        candidate = {r["id"]:r for r in scored if r["arm"]==arm}
        pair = list((base[i],candidate[i]) for i in sorted(expected))
        pairs[arm] = {
            "exact_gains":sum(not a["exact"] and b["exact"] for a,b in pair),
            "exact_losses":sum(a["exact"] and not b["exact"] for a,b in pair),
            "new_false_accepts":sum(not a["target_neg_false_accept"] and b["target_neg_false_accept"] for a,b in pair),
            "new_noise_hallucinations":sum(not a["noise_hallucination"] and b["noise_hallucination"] for a,b in pair),
            "new_mixed_losses":sum(a["both_scripts"] and not b["both_scripts"] for a,b in pair),
            "changed_header_clips":sum(b["header_changes"]>0 for _,b in pair),
        }
    # Не выдаём автоматический вердикт go-live: в прежнем наборе нет
    # независимых контролей чужих языков, и объём отрицаний ограничен.
    return dict(meta=meta, metrics=dict(metrics), paired=pairs,
                product_default="neutral", per_record=scored,
                limitations=["Нет отдельной независимой панели речи вне RU/EN",
                             "Выборка повторно используется для диагностики, не окончательной приёмки"])


def recover_summary(path):
    """Восстанавливаем целые агрегаты старого отчёта, оборванного в per_record.

    Метрики и парные изменения уже записаны до массива per_record.
    Не выдаём неполный массив за полный; ничего не декодируем заново.
    """
    raw = path.read_text(encoding="utf-8")
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        prefix, marker, _ = raw.partition('\n  "per_record": [')
        if not marker or not prefix.rstrip().endswith(","):
            raise ValueError("Отчёт оборван до завершения агрегатов")
        result = json.loads(prefix.rstrip()[:-1] + "\n}")
    required = {"meta", "metrics", "paired", "product_default"}
    if set(result) != required:
        raise ValueError("Не удалось восстановить все обязательные поля")
    expected = (*ARMS, *SELECTIVE)
    metrics = result["metrics"]
    if set(metrics["all"]) != set(expected) or set(result["paired"]) != set(expected[1:]):
        raise ValueError("Неполные агрегаты режимов")
    totals = [metrics["all"][a]["n"] for a in expected]
    if len(set(totals)) != 1 or totals[0] <= 0:
        raise ValueError("Число записей в режимах не совпадает")
    result["recovery"] = {"summary_complete": True, "per_record_complete": False,
                          "reason": "Ошибка сериализации старого отчёта"}
    result["limitations"] = ["Нет отдельной независимой панели речи вне RU/EN",
                             "Выборка повторно используется для диагностики, не окончательной приёмки",
                             "Восстановлены только агрегаты и парные подсчёты, без записей per_record"]
    return result


def write_report(output, result):
    # Сначала сериализуем всё: ошибка типа не должна оставлять обрывок.
    payload = json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+"\n"
    output.parent.mkdir(parents=True,exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8",
                dir=output.parent, prefix=".qwen-mask-", delete=False) as file:
            temp = Path(file.name)
            file.write(payload)
            file.flush()
            os.fsync(file.fileno())
        # Атомарно публикуем готовый файл без перезаписи существующего.
        os.link(temp, output)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--output", type=Path, help="Новый JSON; по умолчанию reports/")
    parser.add_argument("--recover", type=Path,
                        help="Извлечь готовые агрегаты из старого оборванного JSON без запуска модели")
    args = parser.parse_args()
    root = args.root.expanduser().resolve()
    prefix = "stt-qwen-language-mask-recovered" if args.recover else "stt-qwen-language-mask"
    try:
        output = resolve_report_path(args.output or new_report_path(prefix, ".json"))
    except ValueError as exc:
        parser.error(str(exc))
    if output.exists():
        parser.error("Файл отчёта уже существует; укажи новый --output")
    if args.recover:
        result = recover_summary(args.recover.expanduser().resolve())
    else:
        prepared = load_queue(root)
        rows, meta = run_model(root, prepared)
        result = report(root, prepared, rows, meta)
    write_report(output, result)
    for arm in (*ARMS,*SELECTIVE):
        print(arm, json.dumps(result["metrics"]["all"][arm],ensure_ascii=False))
    print("Парные изменения:", json.dumps(result["paired"],ensure_ascii=False))
    print("Отчёт:",output)


if __name__=="__main__":
    main()
