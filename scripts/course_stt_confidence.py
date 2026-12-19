#!/usr/bin/env python3
"""Проверка сигнала неопределённости Qwen без изменения декодирования.

Одна модель, штатная генерация, наблюдение за уже возвращаемыми token/logprobs.
Настройка только на calibration, проверка на прежних holdout/live/фонетике.
Не является разрешением на автоматическую учебную оценку.
"""
import argparse
from collections import Counter, defaultdict
from contextlib import contextmanager, nullcontext
import importlib.metadata
import math
import os
from pathlib import Path
import re
import resource
import sys
import time

from course_qwen_runtime import (REPO, REVISION, VERSIONS, MAX_GENERATION_TOKENS,
                                 MAX_TEXT, supported_course_script, language_hint)
from course_qwen_smoke import read_audio
from course_stt_quality import (atomic, file_sha, get, production_pcm, signal_metrics,
                                prepare_audio, policy_rows, score, sha)
from course_stt_signal_context import frozen, PARITY, DEFAULT_PRIOR
from course_stt_edge_silence import prepare_jobs, DEFAULT_PANEL, CV6
from qwen_language_mask import MaskSpec, install_sampler, resolve_sampler_hook
from report_paths import REPORTS, resolve_report_path

DEFAULT_OUT = REPORTS / "stt-confidence-v1"
PRIMARY = "min_logp"
FEATURES = (PRIMARY, "mean_logp", "first_logp", "min_margin")
MIN_ACCEPTED = 20
MIN_COVERAGE = .5
TARGET_EXACT = .98


@contextmanager
def observe_stream(model, callback):
    """Не заменяем sampler, токены, параметры или возвращаемые logprobs."""
    target, cls, original, _ = resolve_sampler_hook(model)
    owned = "stream_generate" in cls.__dict__
    streams = []

    def wrapped(instance, *args, **kwargs):
        generator = original(instance, *args, **kwargs)
        if instance is not target:
            yield from generator
            return
        stream = []
        streams.append(stream)
        try:
            for pair in generator:
                token, logprobs = pair
                stream.append(callback(token, logprobs))
                yield pair
        finally:
            generator.close()

    cls.stream_generate = wrapped
    try:
        yield streams
        if not streams:
            raise RuntimeError("Наблюдатель stream_generate не был вызван")
    finally:
        if owned:
            cls.stream_generate = original
        else:
            del cls.stream_generate


def token_observer(mx, vocab_size):
    def observe(token, logprobs):
        i = int(token.item() if hasattr(token, "item") else token)
        if logprobs.ndim not in (1, 2) or logprobs.size != logprobs.shape[-1]:
            raise RuntimeError("Неожиданная форма logprobs; аудит остановлен")
        if logprobs.size < vocab_size or not 0 <= i < logprobs.size:
            raise RuntimeError("Несовместимый словарь logprobs")
        z = logprobs.reshape(-1).astype(mx.float32)
        # Повторная нормализация устойчива и для logits, и для log-softmax.
        selected = z[i] - mx.logsumexp(z)
        best = mx.topk(z, k=2)
        maximum = mx.max(best)
        margin = maximum - mx.min(best)
        if float((maximum - z[i]).item()) > .001:
            raise RuntimeError("Наблюдается не greedy token; аудит остановлен")
        # Ничего не сохраняем из полного вектора и не передаём его обратно.
        lp, gap = float(selected.item()), float(margin.item())
        if not math.isfinite(lp) or not math.isfinite(gap) or lp > .001 or gap < 0:
            raise RuntimeError("Некорректные вероятности")
        return i, min(0., lp), gap
    return observe


def summarize_trace(streams, tokenizer, eos, text):
    """Сигнал только от тела ASR; проверяем соответствие реально выданному тексту."""
    def decode(ids):
        return tokenizer.decode(ids, skip_special_tokens=False,
                                clean_up_tokenization_spaces=False)
    bodies, values = [], []
    for stream in streams:
        end = next((i for i, t in enumerate(stream) if t[0] in eos), len(stream))
        if end >= MAX_GENERATION_TOKENS:
            return None, "generation_cap"
        tokens = [t[0] for t in stream[:end]]
        # У neutral ASR язык идёт отдельным заголовком. Не считаем его
        # вероятности частью достоверности речи. Не угадываем номер delimiter.
        header_end = None
        for n in range(1, min(len(tokens), 32) + 1):
            tag = re.fullmatch(r"language ([^<>\n]+)<asr_text>", decode(tokens[:n]))
            if tag:
                header_end = n
                if tag.group(1).strip().casefold() not in ("english", "russian"):
                    return None, "outside_or_unknown_header"
                break
        if header_end is None:
            return None, "header_unverified"
        body = tokens[header_end:]
        decoded = decode(body).strip()
        if "<asr_text>" in decoded or any(t in eos for t in body):
            return None, "body_unverified"
        bodies.append(decoded)
        values.extend(stream[header_end:end])
    if " ".join(" ".join(bodies).split()) != " ".join(text.split()):
        return None, "body_unverified"
    if not values or not text.strip():
        return None, "empty"
    probs = [v[1] for v in values]
    return dict(tokens=len(values), min_logp=min(probs),
                mean_logp=sum(probs)/len(probs), first_logp=probs[0],
                min_margin=min(v[2] for v in values)), "observed"


def load_decoder():
    import mlx.core as mx
    from mlx_audio.stt.utils import load_model
    from huggingface_hub import snapshot_download
    versions = {k: importlib.metadata.version(k) for k in VERSIONS}
    if versions != VERSIONS:
        raise RuntimeError("Нужны закреплённые версии " + str(VERSIONS))
    path = Path(snapshot_download(REPO, revision=REVISION, local_files_only=True))
    if path.name != REVISION:
        raise RuntimeError("Не совпадает ревизия Qwen")
    start = time.perf_counter()
    model = load_model(str(path))
    meta = dict(model=REPO, revision=REVISION, versions=versions,
                load_ms=round((time.perf_counter()-start)*1000), model_loads=1)
    tokenizer = model._tokenizer
    eos = frozenset(model._eos_token_ids())
    observer = token_observer(mx, len(tokenizer))
    mask_spec = None
    mask_cache = {}

    def decode(audio, traced):
        nonlocal mask_spec
        start = time.perf_counter()
        pcm, flat = production_pcm(audio)
        sig = signal_metrics(pcm)
        if flat:
            return (dict(text="", output="", language=None, error=None, changes=0,
                         retry=0, ms=0., gain=1., pad=0), None, "flat")
        padded, gain, pad = prepare_audio(pcm, "neutral", sig)
        kwargs = dict(language=None, temperature=0., top_p=1., top_k=0,
                      max_tokens=MAX_GENERATION_TOKENS, verbose=False)

        def attempt(masked, trace=False):
            nonlocal mask_spec
            start_attempt = time.perf_counter()
            mx.random.seed(42)
            if masked:
                if mask_spec is None:
                    mask_spec = MaskSpec(tokenizer, eos)
                hook = install_sampler(model, mx, mask_spec, "header-script", mask_cache)
            elif trace:
                hook = observe_stream(model, observer)
            else:
                hook = nullcontext([])
            with hook as captured:
                result = model.generate(padded, **kwargs)
            text = result.text
            if not isinstance(text, str) or len(text) > MAX_TEXT or "\x00" in text:
                raise RuntimeError("Некорректный результат Qwen")
            lang = getattr(result, "language", None)
            return (dict(text=text.strip(), language=lang if isinstance(lang, str) else None,
                         error=None, changes=sum(s.header_changed for s in captured) if masked else 0,
                         ms=round((time.perf_counter()-start_attempt)*1000, 3)), captured)

        neutral, streams = attempt(False, traced)
        retry = bool(neutral["text"] and not supported_course_script(neutral["text"]))
        masked = attempt(True)[0] if retry else neutral
        row = policy_rows(dict(neutral=neutral, header=neutral, **{
            "header-script": masked, "header-pad": neutral, "header-pad-level": neutral
        }))["baseline"]
        features, status = None, "not_traced"
        if traced:
            if retry:
                status = "mask_retry"
            elif not row["output"]:
                status = "empty"
            elif language_hint(row["output"], row["language"])[0] not in ("en", "ru", "mixed"):
                status = "outside_language"
            else:
                features, status = summarize_trace(streams, tokenizer, eos, row["output"])
        row.update(gain=gain, pad=pad, ms=round((time.perf_counter()-start)*1000, 3))
        return row, features, status

    def usage():
        return dict(mlx_peak_bytes=int(mx.get_peak_memory()),
                    rss_peak_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    return decode, meta, usage


def eligible(row):
    return row["features"] is not None and row["parity"] and not row["score"]["error"]


def accepted(row, threshold):
    return threshold is not None and eligible(row) and row["features"][PRIMARY] >= threshold


def selection(rows, threshold):
    verbatim = [r for r in rows if r["score"]["exact_n"]]
    chosen = [r for r in rows if accepted(r, threshold)]
    recognized = [r for r in chosen if r["score"]["exact_n"]]
    correct = sum(r["score"]["exact"] for r in recognized)
    return dict(verbatim=len(verbatim), observed=sum(eligible(r) for r in verbatim),
                accepted=len(recognized), correct=correct, wrong=len(recognized)-correct,
                coverage=len(recognized)/len(verbatim) if verbatim else None,
                exact=correct/len(recognized) if recognized else None,
                negative_false_accepts=sum(r["score"]["false_accept"] for r in recognized),
                noise_accepted=sum(r["score"]["noise"] for r in chosen),
                outside_accepted=sum(r["score"]["outside"] for r in chosen),
                rejected_wrong=sum(1-r["score"]["exact"] for r in verbatim if not accepted(r, threshold)))


def fit_threshold(rows):
    # Один заранее выбранный показатель; не выбирать лучший на holdout.
    calibration = [r for r in rows if r["score"]["exact_n"]]
    thresholds = sorted({r["features"][PRIMARY] for r in calibration if eligible(r)})
    for threshold in thresholds:
        m = selection(rows, threshold)
        if (m["accepted"] >= MIN_ACCEPTED and m["coverage"] >= MIN_COVERAGE and
                m["exact"] >= TARGET_EXACT and not m["negative_false_accepts"] and
                not m["noise_accepted"] and not m["outside_accepted"]):
            return threshold
    return None


def auc(rows, feature):
    positive = [r["features"][feature] for r in rows if r["score"]["exact_n"] and
                r["score"]["exact"] and eligible(r)]
    negative = [r["features"][feature] for r in rows if r["score"]["exact_n"] and
                not r["score"]["exact"] and eligible(r)]
    n = len(positive)*len(negative)
    return dict(correct=len(positive), wrong=len(negative),
                auc=sum((a > b)+.5*(a == b) for a in positive for b in negative)/n if n else None)


def aggregate(rows):
    calibration = [r for r in rows if r["score"]["subset"] == "calibration"]
    threshold = fit_threshold(calibration) if all(r["parity"] for r in rows) else None
    groups = defaultdict(list)
    for r in rows:
        s = r["score"]
        groups[s["subset"]].append(r)
        groups[s["subset"]+"/"+s["slice"]].append(r)
        if s["seconds"] <= 3.5:
            groups[s["subset"]+"/short"].append(r)
    metrics = {k: dict(selection(v, threshold),
                       all_observed=selection(v, -math.inf),
                       # Фиксированные отсечки дают кривую риска даже если
                       # строгого порога на calibration вообще не существует.
                       fixed_cutoffs={str(p): selection(v, math.log(p))
                                      for p in (.25, .5, .7, .85, .95)},
                       auc={f: auc(v, f) for f in FEATURES},
                       statuses=dict(Counter(r["status"] for r in v)))
               for k, v in sorted(groups.items())}
    return dict(threshold=threshold, primary=PRIMARY,
                requirements=dict(minimum_accepted=MIN_ACCEPTED, minimum_coverage=MIN_COVERAGE,
                                  target_exact=TARGET_EXACT),
                metrics=metrics, release="not_authorized")


def latency_stats(rows):
    active = [r for r in rows if r["base_ms"] > 0]
    def quantile(values, q):
        if not values:
            return None
        values = sorted(values)
        return round(values[math.ceil(q*len(values))-1], 3)
    return dict(n=len(active), **{
        f"{name}_p{int(q*100)}_ms": quantile([r[key] for r in active], q)
        for name, key in (("normal", "base_ms"), ("observed", "traced_ms"))
        for q in (.5, .95)
    }, **{
        f"overhead_p{int(q*100)}_ms": quantile([r["traced_ms"]-r["base_ms"] for r in active], q)
        for q in (.5, .95)
    })


def compare_rows(ref, audio, decode, previous=None, old_hypothesis=None, rotate=0):
    # Попарно на одном PCM, меняем порядок, чтобы уменьшить перекос прогрева.
    passes = {}
    for traced in (False, True) if rotate % 2 == 0 else (True, False):
        passes[traced] = decode(audio, traced)
    base, _, _ = passes[False]
    observed, features, status = passes[True]
    keys = ("text", "output", "language", "error", "retry", "changes")
    parity = all(base[k] == observed[k] for k in keys)
    base_score = score(ref, base)
    numeric_parity = (previous is None or all(base_score[k] == previous[k] for k in PARITY))
    old_text_parity = old_hypothesis is None or base["output"] == old_hypothesis.strip()
    return dict(id=ref["id"], parity=parity and numeric_parity and old_text_parity,
                exact_text_parity=parity, prior_numeric_parity=numeric_parity,
                prior_phone_text_parity=old_text_parity, features=features, status=status,
                base_ms=base["ms"], traced_ms=observed["ms"], score=base_score)


def run(prior, panel, cv6, out):
    if out.resolve() in (prior.resolve(), panel.resolve(), cv6.resolve()):
        raise ValueError("Новый отчёт не должен перезаписать прежний")
    manifest, previous = frozen(prior)
    phone = prepare_jobs(panel, cv6)
    fingerprint = dict(revision=REVISION, baseline=file_sha(prior/"share.json"),
                       manifest=file_sha(prior/"manifest.LOCAL.json"),
                       phone={n:file_sha(panel/n) for n in ("share.json", "references.json",
                                                           "blind.json", "transcripts.LOCAL.json")},
                       code={p.name:file_sha(p) for p in (Path(__file__),
                             Path(__file__).with_name("course_stt_quality.py"),
                             Path(__file__).with_name("course_stt_signal_context.py"),
                             Path(__file__).with_name("course_stt_edge_silence.py"),
                             Path(__file__).with_name("course_stt_phonetics.py"),
                             Path(__file__).with_name("course_qwen_runtime.py"),
                             Path(__file__).with_name("qwen_language_mask.py"),
                             Path(__file__).with_name("course_qwen_mask_audit.py"),
                             Path(__file__).with_name("course_qwen_smoke.py"))})
    jobs = []
    for r in manifest["records"]:
        # Проверяем все аудио, в том числе при возобновлении.
        read_audio(Path(r["path"]), r["sha256"])
        jobs.append((r, None, previous[r["id"]]["scores"]["baseline"], None))
    fingerprint["phonetic_pcm"] = {str(j["cid"]): sha(j["pcm"].tobytes()) for j in phone}
    for j in phone:
        r = dict(id="phonetic-"+str(j["cid"]), subset="phonetic_"+j["source"],
                 slice=j["variant"], seconds=len(j["pcm"])/16000,
                 reference=j["reference"], target="", scoring=j["kind"])
        jobs.append((r, j["pcm"], None, j["old_hypothesis"]))
    out.mkdir(parents=True, exist_ok=True)
    state = out/"fingerprint.json"
    if state.exists() and get(state) != fingerprint:
        raise ValueError("Изменились данные или код; нужен другой --output")
    atomic(state, fingerprint)
    rows, pending = [], []
    for i, (r, pcm, before, hyp) in enumerate(jobs):
        path = out/"records"/(r["id"]+".json")
        if path.exists():
            saved = get(path)
            if saved["fingerprint"] != fingerprint or saved["row"]["id"] != r["id"]:
                raise ValueError("Несовместимый журнал")
            rows.append(saved["row"])
        else:
            pending.append((i, r, pcm, before, hyp, path))
    if pending:
        decode, meta, usage = load_decoder()
        atomic(out/"last-model.json", meta)
        print("Одна локальная модель:", meta, flush=True)
        for i, r, pcm, before, hyp, path in pending:
            x = pcm if pcm is not None else read_audio(Path(r["path"]), r["sha256"])
            row = compare_rows(r, x, decode, before, hyp, i)
            atomic(path, dict(fingerprint=fingerprint, row=row))
            rows.append(row)
            if len(rows) == 1 or len(rows) % 10 == 0 or len(rows) == len(jobs):
                print(f"Достоверность Qwen: {len(rows)}/{len(jobs)}", flush=True)
        meta.update(usage())
        atomic(out/"last-model.json", meta)
    else:
        meta = get(out/"last-model.json")
    mismatches = [r["id"] for r in rows if not r["parity"]]
    report = dict(protocol="confidence-v1", fingerprint=fingerprint, meta=meta,
                  counts=dict(Counter(r["score"]["subset"] for r in rows)),
                  parity=dict(compared=len(rows), mismatches=mismatches),
                  analysis=aggregate(rows), per_record=rows,
                  latency=dict(all=latency_stats(rows),
                               short=latency_stats([r for r in rows if r["score"]["seconds"] <= 3.5])),
                  limits=["Это ранее исследованные записи, не новая слепая проверка.",
                          "Наблюдение не исправляет транскрипцию.",
                          "Вероятность токена не является вероятностью правильного ответа ученика.",
                          "Прокси/сценарные записи не используются для настройки и ROC.",
                          "Время включает измерение распределения и синхронизацию MLX."])
    report["analysis"]["invalid_parity"] = bool(mismatches)
    atomic(out/"share.json", report)
    print("Паритет:", len(rows)-len(mismatches), "/", len(rows), flush=True)
    print("Передай только:", out/"share.json", flush=True)


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--prior", type=Path, default=DEFAULT_PRIOR)
    p.add_argument("--phonetics", type=Path, default=DEFAULT_PANEL)
    p.add_argument("--cv6", type=Path, default=CV6)
    p.add_argument("--output", type=Path, default=DEFAULT_OUT)
    a = p.parse_args()
    if os.environ.get("AI_TUTOR_QWEN_MASK", "1") != "1":
        raise RuntimeError("Нужна прежняя политика Qwen с условной маской")
    run(a.prior.expanduser().resolve(), a.phonetics.expanduser().resolve(),
        a.cv6.expanduser().resolve(), resolve_report_path(a.output))


if __name__ == "__main__":
    main()
