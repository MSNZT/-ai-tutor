#!/usr/bin/env python3
"""Целевой повторный аудит предобработки и нейтрального контекста Qwen.

Одна установленная модель, тот же замороженный набор, без изменения runtime.
Разметка доступна только метрикам. Никаких ответов курса в декодере.
"""
import argparse
from collections import Counter, defaultdict
from contextlib import nullcontext
import importlib.metadata
import inspect
import math
from pathlib import Path
import resource
import sys
import time

from course_qwen_runtime import REPO, REVISION, VERSIONS, RATE, MAX_GENERATION_TOKENS, supported_course_script
from course_qwen_smoke import read_audio
from course_stt_quality import (atomic, file_sha, get, production_pcm, signal_metrics,
                                score, summarize, valid_id, policy_rows)
from qwen_language_mask import MaskSpec, install_sampler
from report_paths import REPORTS, resolve_report_path

ARMS = ("baseline", "asym-pad", "activity-pad", "gain-only", "context-only", "combined")
# Константа для ВСЕХ примеров, включая неверную речь, шум и чужой язык.
CONTEXT = ("Запись ученика, который общается на русском и изучает английский. "
           "Транскрибируй фактически произнесённую речь дословно. "
           "Сохраняй ошибки, порядок слов, незаконченные фразы и переходы между языками. "
           "Не исправляй, не переводи и ничего не додумывай.")
DEFAULT_PRIOR = REPORTS / "stt-quality-v1"
DEFAULT_OUT = REPORTS / "stt-signal-context-v1"
COUNTS = {"calibration": 145, "holdout": 226, "live": 35}
PARITY = ("words", "edits", "chars", "char_edits", "exact", "exact_n", "positive_accept",
          "false_accept", "noise_output", "outside_nonempty", "outside_pair",
          "outside_changed", "mixed_retained", "prompt_match", "proxy_edits",
          "empty", "error", "foreign_script", "predicted_label", "retry")
REGRESSIONS = {"false_accept": "new_false_accepts", "noise_output": "new_noise_outputs",
               "error": "new_technical_errors", "empty": "new_empty",
               "outside_pair": "new_outside_pair"}


def activity_metrics(audio):
    """Энергетическая оценка интервала, НЕ VAD и не определение начала фонемы.

    Не обрезает и не растягивает звук. При сомнении оставляет baseline.
    """
    import numpy as np
    frame = RATE // 50  # 20 мс
    padded = np.pad(audio, (0, (-len(audio)) % frame))
    energy = np.sqrt(np.mean(padded.reshape(-1, frame) ** 2, axis=1))
    floor, high = map(float, np.quantile(energy, (.15, .95)))
    threshold = max(.0015, 2.5 * floor, .12 * high)
    active = energy >= threshold
    # Изолированные 20-мс всплески не считаем убедительной активностью.
    left = np.r_[False, active[:-1]]
    right = np.r_[active[1:], False]
    idx = np.flatnonzero(active & (left | right))
    reliable = bool(len(idx) >= 2 and high >= max(.003, 3 * floor))
    result = dict(reliable=reliable, noise_floor=floor, rms_p95=high,
                  threshold=float(threshold), active_ms=int(len(idx) * 20),
                  span_ms=None, lead_ms=None, tail_ms=None, active_rms_p85=None)
    if reliable:
        begin = int(idx[0]) * frame
        end = min(len(audio), (int(idx[-1]) + 1) * frame)
        result.update(span_ms=round((end - begin) * 1000 / RATE, 3),
                      lead_ms=round(begin * 1000 / RATE, 3),
                      tail_ms=round((len(audio) - end) * 1000 / RATE, 3),
                      active_rms_p85=float(np.quantile(energy[idx], .85)))
    return result


def settings(arm, signal, activity):
    """Решение определяется только измерениями звука и фиксированным arm."""
    left = right = 1600
    gain = 1.
    if arm not in ARMS:
        raise ValueError("Неизвестный режим")
    if arm == "asym-pad" and signal["seconds"] <= 3.5:
        # Точная предложенная гипотеза по полной длительности/head_rms.
        if signal["seconds"] >= .75 or signal["head_rms"] > .01:
            left, right = 4800, 2400
    if arm in ("activity-pad", "combined") and activity["reliable"] and signal["seconds"] <= 8:
        span = activity["span_ms"]
        lead = activity["lead_ms"]
        tail = activity["tail_ms"]
        # Сверхкороткое слово не растягиваем; уже имеющаяся тишина
        # учитывается, так что 300 мс не добавляются поверх длинной паузы.
        if 600 <= span <= 3500 and (span >= 750 or lead < 50):
            left = max(1600, min(4800, round((300 - lead) * RATE / 1000)))
            right = max(1600, min(2400, round((150 - tail) * RATE / 1000)))
    if arm in ("gain-only", "combined") and activity["reliable"]:
        rms = activity["active_rms_p85"]
        if 0 < rms < .03 and signal["peak"] > 0:
            # Статическое bounded gain, не динамический AGC. Не повышаем
            # громкость фона без убедительной активности, не клиппируем.
            gain = max(1., min(3., .08 / rms, .9 / signal["peak"]))
    return int(left), int(right), float(gain), arm in ("context-only", "combined")


def decode_all(audio, decode, rotate=0):
    import numpy as np
    pcm, flat = production_pcm(audio)
    signal = signal_metrics(pcm)
    activity = activity_metrics(pcm)
    rows, cache = {}, {}
    order = ARMS[rotate % len(ARMS):] + ARMS[:rotate % len(ARMS)]
    for arm in order:
        cfg = settings(arm, signal, activity)
        left, right, gain, context = cfg
        if flat:
            row = dict(text="", output="", language=None, error=None, changes=0, retry=0, ms=0.)
            left = right = 0
            gain = 1.
        elif cfg in cache:
            row = dict(cache[cfg])
        else:
            padded = np.pad((pcm * gain).astype(np.float32, copy=False), (left, right))
            row = decode(padded, context)
            cache[cfg] = dict(row)
        rows[arm] = dict(row, pad=left, pad_left=left, pad_right=right,
                         gain=gain, context=context)
    return rows, signal, activity, flat, len(cache)


def load_decoder(model=None):
    import mlx.core as mx
    from mlx_audio.stt.utils import load_model
    from huggingface_hub import snapshot_download
    versions = {k: importlib.metadata.version(k) for k in VERSIONS}
    if versions != VERSIONS:
        raise RuntimeError("Нужны закреплённые версии runtime " + str(VERSIONS))
    path = Path(snapshot_download(REPO, revision=REVISION, local_files_only=True))
    if path.name != REVISION:
        raise RuntimeError("Не совпадает ревизия Qwen")
    started = time.perf_counter()
    if model is None:
        model = load_model(str(path))
    meta = dict(model=REPO, revision=REVISION, versions=versions,
                load_ms=round((time.perf_counter() - started) * 1000), model_loads=1)
    # Не игнорировать prompt silently, если у установленного API нет аргумента.
    if "system_prompt" not in inspect.signature(model.generate).parameters:
        raise RuntimeError("У установленной Qwen нет явного аргумента system_prompt; нужен разбор API, не fallback")
    started = time.perf_counter()
    spec = MaskSpec(model._tokenizer, model._eos_token_ids())
    meta["mask_ms"] = round((time.perf_counter() - started) * 1000)
    mask_cache = {}

    def decode(audio, use_context):
        kwargs = dict(language=None, temperature=0., top_p=1., top_k=0,
                      max_tokens=MAX_GENERATION_TOKENS, verbose=False)
        if use_context:
            kwargs["system_prompt"] = CONTEXT

        def attempt(masked):
            started = time.perf_counter()
            try:
                mx.random.seed(42)
                hook = install_sampler(model, mx, spec, "header-script", mask_cache) if masked else nullcontext([])
                with hook as samplers:
                    result = model.generate(audio, **kwargs)
                text = result.text
                if not isinstance(text, str) or len(text) > 16000 or "\x00" in text:
                    raise ValueError("Некорректный ответ ASR")
                lang = getattr(result, "language", None)
                row = dict(text=text.strip(), language=lang if isinstance(lang, str) else None,
                           error=None, changes=sum(s.header_changed for s in samplers))
            except Exception as exc:
                row = dict(text="", language=None, error=type(exc).__name__, changes=0)
            return dict(row, ms=round((time.perf_counter() - started) * 1000, 3))

        # Тот же neutral + условный retry, что в базовой политике прежнего
        # аудита. Ни один arm не форсирует язык и не подменяет валидный текст.
        neutral = attempt(False)
        retry = bool(not neutral["error"] and neutral["text"] and not supported_course_script(neutral["text"]))
        masked = attempt(True) if retry else neutral
        return policy_rows(dict(neutral=neutral, header=neutral, **{
            "header-script": masked, "header-pad": neutral, "header-pad-level": neutral
        }))["baseline"]

    def usage():
        return dict(mlx_peak_bytes=int(mx.get_peak_memory()),
                    rss_peak_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    return decode, meta, usage


def paired(rows, arm):
    n = [(r["scores"]["baseline"], r["scores"][arm]) for r in rows]
    return dict(exact_gains=sum(a["exact"] < b["exact"] for a, b in n),
                exact_losses=sum(a["exact"] > b["exact"] for a, b in n),
                **{name: sum(not a[k] and b[k] for a, b in n) for k, name in REGRESSIONS.items()},
                lost_mixed=sum(a["mixed_retained"] and not b["mixed_retained"] for a, b in n))


def aggregate(cases):
    groups = defaultdict(list)
    for c in cases:
        row = c["scores"]["baseline"]
        groups[(row["subset"], "all")].append(c)
        groups[(row["subset"], row["slice"])].append(c)
        if row["exact_n"] and row["seconds"] <= 3.5:
            groups[(row["subset"], "short_verbatim")].append(c)
        if row["negative"]:
            groups[(row["subset"], "intentional_wrong")].append(c)
    result = defaultdict(dict)
    for (subset, label), rows in groups.items():
        result[subset][label] = dict(
            metrics={arm: summarize([{**c["scores"][arm], "flat": c["flat"]} for c in rows]) for arm in ARMS},
            paired={arm: paired(rows, arm) for arm in ARMS[1:]},
            changed_settings={arm: sum(any(c["scores"][arm][k] != c["scores"]["baseline"][k]
                                          for k in ("gain", "pad_left", "pad_right", "context"))
                                       for c in rows) for arm in ARMS[1:]})
    return dict(result)


def exploratory_decision(result, parity):
    """Не release gate: старая проверочная панель уже известна при проектировании."""
    if parity["mismatches"]:
        return dict(candidate=None, reason="Расхождение численных метрик нового и прежнего baseline", product_switch=False)
    options = []
    for arm in ARMS[1:]:
        c = result["calibration"]
        short = c["short_verbatim"]["metrics"]
        full = c["all"]["metrics"]
        regress = c["all"]["paired"][arm]
        if (short[arm]["exact"] > short["baseline"]["exact"] and
                full[arm]["wer"] <= full["baseline"]["wer"] and
                full[arm]["proxy_edits"] <= full["baseline"]["proxy_edits"] and
                not any(regress[k] for k in (*REGRESSIONS.values(), "lost_mixed"))):
            options.append((arm, short[arm]["exact"], full[arm]["wer"]))
    if not options:
        return dict(candidate=None, reason="Нет улучшения калибровочной короткой речи без регрессий",
                    product_switch=False)
    arm = sorted(options, key=lambda x: (-x[1], x[2], ARMS.index(x[0])))[0][0]
    regressions = []
    for sub in ("holdout", "live"):
        all_ = result[sub]["all"]
        short = result[sub]["short_verbatim"]["metrics"]
        if short[arm]["exact"] <= short["baseline"]["exact"]:
            regressions.append(sub + ": no_short_gain")
        for key in (*REGRESSIONS.values(), "lost_mixed"):
            if all_["paired"][arm][key]:
                regressions.append(sub + ": " + key)
        for label, item in result[sub].items():
            if label in ("all", "short_verbatim", "intentional_wrong"):
                continue
            b, a = item["metrics"]["baseline"], item["metrics"][arm]
            if a["edits"] > b["edits"] or a["proxy_edits"] > b["proxy_edits"]:
                regressions.append(sub + ": " + label + ": WER_regression")
    return dict(candidate=arm, status="regression" if regressions else "exploratory_only",
                regressions=regressions, product_switch=False)


def frozen(prior):
    manifest = get(prior / "manifest.LOCAL.json")
    report = get(prior / "share.json")
    state = get(prior / "fingerprint.json")
    from course_stt_quality import sha
    import json
    manifest_sha = sha(json.dumps(manifest, sort_keys=True, ensure_ascii=False).encode())
    if (state != report["fingerprint"] or state["manifest_sha"] != manifest_sha or
            state["revision"] != REVISION or report["meta"]["model"] != REPO or
            report["meta"]["versions"] != VERSIONS or report["counts"] != COUNTS):
        raise ValueError("Не совпадает завершённый аудит 406 клипов")
    records = manifest["records"]
    counts = dict(Counter(r["subset"] for r in records))
    previous = {r["id"]: r for r in report["per_record"]}
    ids = {r["id"] for r in records}
    if (counts != COUNTS or len(ids) != len(records) or len(previous) != len(records) or
            len(report["per_record"]) != len(records) or set(previous) != ids or
            not all(valid_id(r["id"]) for r in records)):
        raise ValueError("Неполная или неоднозначная панель")
    for r in records:
        # Проверяем локальный журнал, включая связь исходного SHA и результата.
        old = get(prior / "records" / (r["id"] + ".json"))
        if (old["fingerprint"] != state or old["sha256"] != r["sha256"] or
                old["scores"]["baseline"] != previous[r["id"]]["scores"]["baseline"]):
            raise ValueError("Предыдущий журнал не соответствует замороженной панели")
    return manifest, previous


def run(prior, output):
    if prior.resolve() == output.resolve():
        raise ValueError("Новый отчёт не должен перезаписать прежний")
    manifest, previous = frozen(prior)
    fingerprint = dict(revision=REVISION, previous_report_sha=file_sha(prior / "share.json"),
                       manifest_sha=file_sha(prior / "manifest.LOCAL.json"),
                       code={p.name: file_sha(p) for p in (Path(__file__),
                             Path(__file__).with_name("course_stt_quality.py"),
                             Path(__file__).with_name("course_qwen_runtime.py"),
                             Path(__file__).with_name("qwen_language_mask.py"),
                             Path(__file__).with_name("course_qwen_mask_audit.py"),
                             Path(__file__).with_name("course_qwen_smoke.py"))},
                       arms=list(ARMS), prompt=CONTEXT)
    output.mkdir(parents=True, exist_ok=True)
    state = output / "fingerprint.json"
    if state.exists() and get(state) != fingerprint:
        raise ValueError("Изменены данные или код; укажи новый --output")
    atomic(state, fingerprint)
    # Проверяем все аудиофайлы, включая завершённые при возобновлении.
    for r in manifest["records"]:
        read_audio(Path(r["path"]), r["sha256"])
    cases, pending = [], []
    for index, r in enumerate(manifest["records"]):
        path = output / "records" / (r["id"] + ".json")
        if path.exists():
            c = get(path)
            if (c["fingerprint"] != fingerprint or c["sha256"] != r["sha256"] or
                    c["id"] != r["id"] or set(c["scores"]) != set(ARMS)):
                raise ValueError("Несовместимая запись возобновления")
            cases.append(c)
        else:
            pending.append((index, r, path))
    meta = dict(model=REPO, revision=REVISION, versions=VERSIONS, model_loads=0)
    if pending:
        decode, meta, usage = load_decoder()
        atomic(output / "last-model.json", meta)
        print("Одна локальная модель:", meta, flush=True)
        for i, r, path in pending:
            x = read_audio(Path(r["path"]), r["sha256"])
            variants, sig, activity, flat, calls = decode_all(x, decode, i)
            scored = {}
            for arm, row in variants.items():
                scored[arm] = dict(score({**r, "seconds": sig["seconds"]}, row),
                                   pad_left=row["pad_left"], pad_right=row["pad_right"],
                                   context=row["context"])
            c = dict(id=r["id"], sha256=r["sha256"], fingerprint=fingerprint,
                     signal=sig, activity=activity, flat=flat, distinct_configs=calls, scores=scored)
            atomic(path, c)
            cases.append(c)
            if len(cases) % 10 == 0 or len(cases) == len(manifest["records"]):
                print(f"Аудит сигнала/контекста: {len(cases)}/{len(manifest['records'])}", flush=True)
        meta.update(usage())
        atomic(output / "last-model.json", meta)
    elif (output / "last-model.json").exists():
        meta = get(output / "last-model.json")
    mismatches = []
    for c in cases:
        before = previous[c["id"]]["scores"]["baseline"]
        current = c["scores"]["baseline"]
        diff = [k for k in PARITY if before[k] != current[k]]
        if diff:
            mismatches.append(dict(id=c["id"], fields=diff))
    parity = dict(compared=len(cases), mismatches=mismatches, scope="numeric_scores_not_raw_text")
    result = aggregate(cases)
    report = dict(meta=meta, fingerprint=fingerprint, counts=COUNTS, baseline_parity=parity,
                  limits=["Это исследовательская повторная панель, а не новый слепой тест.",
                          "Энергетические интервалы не доказывают отсутствие обрезанных фонем.",
                          "Прокси и сценарные записи не считаются дословной разметкой.",
                          "Настройки браузера нельзя восстановить по старым PCM."],
                  distinct_configs=sum(c["distinct_configs"] for c in cases), metrics=result,
                  decision=exploratory_decision(result, parity),
                  per_record=[{k: c[k] for k in ("id", "signal", "activity", "flat", "distinct_configs", "scores")}
                              for c in cases])
    atomic(output / "share.json", report)
    print("Решение:", report["decision"], flush=True)
    print("Передай только:", output / "share.json", flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--prior", type=Path, default=DEFAULT_PRIOR)
    p.add_argument("--output", type=Path, default=DEFAULT_OUT)
    a = p.parse_args()
    try:
        run(a.prior.expanduser().resolve(), resolve_report_path(a.output))
    except (ValueError, KeyError, RuntimeError, OSError) as exc:
        print("Аудит остановлен:", type(exc).__name__, str(exc)[:240], file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
