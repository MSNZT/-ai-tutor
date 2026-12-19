#!/usr/bin/env python3
"""Изолированное сравнение Nemotron Unified BF16 с готовым Qwen baseline."""
import argparse
from collections import Counter, defaultdict
import importlib.metadata
import json
import math
from pathlib import Path
import platform
import re
import resource
import subprocess
import threading
import time

from course_qwen_mask_audit import tokens
from course_qwen_runtime import supported_course_script
from course_qwen_smoke import read_audio
from course_stt_quality import (atomic, file_sha, get, production_pcm, score,
                                signal_metrics, summarize)
from course_stt_signal_context import frozen, paired, REGRESSIONS
from report_paths import REPORTS, resolve_report_path

REPO = "mlx-community/nemotron-labs-unified-asr-0.6b-bf16"
VERSIONS = {"mlx": "0.32.5", "mlx-audio": "0.6.12"}
RATE, PAD = 16000, 1600
DELAY_MS = 1120
STREAM_CHUNK = 2560  # 160 ms network-like packets; model has its own lookahead.
DEFAULT_PRIOR = REPORTS / "stt-quality-v1"
DEFAULT_OUT = REPORTS / "stt-nemotron-unified-v1"
ARM = "nemotron"
BAD_PAIRS = (*REGRESSIONS.values(), "lost_mixed")


def fingerprint_versions():
    versions = {k: importlib.metadata.version(k) for k in VERSIONS}
    if versions != VERSIONS:
        raise RuntimeError(f"Нужно отдельное окружение с {VERSIONS}, найдено {versions}")
    # Резолв зависимостей фиксируется для возобновления и сравнения.
    return dict(sorted((d.metadata["Name"], d.version)
                       for d in importlib.metadata.distributions() if d.metadata["Name"]))


def prepare_model(output, requested=None):
    """Единственный сетевой этап: публичные веса, не данные ученика."""
    from huggingface_hub import HfApi, snapshot_download
    state = output / "model.json"
    if state.exists():
        spec = get(state)
        if spec["repo"] != REPO or (requested and spec["revision"] != requested):
            raise ValueError("Ревизия отличается; выбери новый --output")
    else:
        rev = requested or HfApi().model_info(REPO, token=False).sha
        if not isinstance(rev, str) or not re.fullmatch(r"[a-f0-9]{40}", rev):
            raise ValueError("Не удалось закрепить SHA весов")
        spec = dict(repo=REPO, revision=rev)
        atomic(state, spec)
    rev = spec["revision"]
    if not re.fullmatch(r"[a-f0-9]{40}", rev):
        raise ValueError("Невалидная ревизия весов")
    path = None
    if spec.get("download_complete"):
        try:
            path = Path(snapshot_download(REPO, revision=rev, local_files_only=True, token=False))
            if not (path / "config.json").is_file() or not any(path.glob("*.safetensors")):
                path = None
        except Exception:
            pass
    if path is None:
        print("Скачивание закреплённых весов:", REPO, rev, flush=True)
        path = Path(snapshot_download(REPO, revision=rev, token=False))
    if (path.name != rev or not (path / "config.json").is_file()
            or not any(path.glob("*.safetensors"))):
        raise ValueError("Неверный снимок модели")
    atomic(state, dict(repo=REPO, revision=rev, download_complete=True))
    return dict(repo=REPO, revision=rev), path


def load_decoder(path):
    import mlx.core as mx
    from mlx_audio.stt.utils import load_model
    start = time.perf_counter()
    model = load_model(path, strict=True)
    if not model.buffered or model.preprocessor_config.sample_rate != RATE:
        raise RuntimeError("Ожидался Unified buffered ASR 16 кГц, а не другая модель")
    if "auto" not in model.prompt_dictionary:
        raise RuntimeError("В checkpoint нет нейтрального языка auto")
    # API v0.6.12: явный auto, не выводить язык из файла/критерия.
    return model, mx, round((time.perf_counter() - start) * 1000)


def row_from_text(text, ms, pad, error=None):
    if not isinstance(text, str) or len(text) > 16000 or "\x00" in text:
        raise ValueError("Некорректная гипотеза")
    text = text.strip()
    return dict(text=text, output=text if not error and supported_course_script(text) else "",
                language=None, ms=round(ms, 3), error=error, retry=0, changes=0,
                gain=1., pad=pad)


def decode_offline(audio, decode):
    """Тот же PCM16 и padding, что у Qwen baseline. Flat-фильтр общий."""
    import numpy as np
    pcm, flat = production_pcm(audio)
    signal = signal_metrics(pcm)
    if flat:
        return row_from_text("", 0, 0), signal, flat
    padded = np.pad(pcm, (PAD, PAD))
    start = time.perf_counter()
    # Никаких row, эталона, целевого языка или ожидаемой фразы в callback.
    text = decode(padded)
    return row_from_text(text, (time.perf_counter()-start)*1000, PAD), signal, flat


def groups(cases, arm=ARM):
    """Сравнение по одинаковым ID на подмножествах и срезах, не по общему WER."""
    buckets = defaultdict(list)
    for c in cases:
        b = c["scores"]["baseline"]
        subset = b["subset"]
        labels = ["all", b["slice"]]
        if b["exact_n"] and b["seconds"] <= 3.5:
            labels.append("short_verbatim")
        if b["negative"]:
            labels.append("intentional_wrong")
        for label in labels:
            buckets[(subset, label)].append(c)
    out = defaultdict(dict)
    for (subset, label), rows in buckets.items():
        out[subset][label] = dict(
            metrics={a: summarize([{**c["scores"][a], "flat": c["flat"]} for c in rows])
                     for a in ("baseline", arm)},
            paired=paired(rows, arm))
    return dict(out)


def screen(metrics):
    """Ворота лишь к streaming-диагностике, НЕ к включению STT в продукт."""
    fails, gains = [], []
    for subset in ("holdout", "live"):
        labels = metrics[subset]
        for label in ("all", "short_verbatim"):
            v = labels[label]
            b, n = v["metrics"]["baseline"], v["metrics"][ARM]
            if n["exact_n"] != b["exact_n"]:
                raise ValueError("Несовместимые знаменатели")
            if n["exact"] < b["exact"]:
                fails.append(f"{subset}/{label}: потеря дословных попаданий")
            if label == "short_verbatim" and n["exact"] > b["exact"]:
                gains.append(f"{subset}: короткая речь +{n['exact']-b['exact']}")
            if n["edits"] > b["edits"] or n["proxy_edits"] > b["proxy_edits"]:
                fails.append(f"{subset}/{label}: рост числа ошибок")
        p = labels["all"]["paired"]
        # Unified не выдаёт language tag; new_outside_pair не измерим.
        for key in BAD_PAIRS:
            if key != "new_outside_pair" and p[key]:
                fails.append(f"{subset}: {key}={p[key]}")
        for label, v in labels.items():
            if label in ("all", "short_verbatim", "intentional_wrong"):
                continue
            b, n = v["metrics"]["baseline"], v["metrics"][ARM]
            if label.startswith("cv6_") or label.startswith("mixed_") or label in (
                    "personal_mixed", "personal_contrasts", "short_isolated_en",
                    "short_natural_en", "live_short_en", "live_short_ru"):
                if n["edits"] > b["edits"] or n["proxy_edits"] > b["proxy_edits"]:
                    fails.append(f"{subset}/{label}: регрессия")
    if "calibration" in metrics:
        p = metrics["calibration"]["all"]["paired"]
        for key in ("new_false_accepts", "new_noise_outputs", "new_technical_errors"):
            if p[key]:
                fails.append(f"calibration: {key}={p[key]}")
    if not gains:
        fails.append("Нет выигрыша на дословной короткой речи holdout/live")
    # Даже неизвестный язык в латинице нельзя выдать за RU/EN.
    return dict(status="stop" if fails else "stream_probe_allowed", failures=fails,
                short_gains=gains, product_switch=False,
                language_tags_available=False,
                note="Старая панель не является новой независимой приёмкой")


def stream_ids(records, flats):
    """Фиксированный малый срез до просмотра гипотез; до 2 клипов на группу."""
    from course_stt_quality import rank
    grouped = defaultdict(list)
    for r in records:
        if flats[r["id"]] or not .08 <= r["seconds"] <= 15:
            continue
        label = r["slice"]
        if r["subset"] == "live":
            label = "live_" + ("short" if r["seconds"] <= 3.5 else "long")
        if label in ("short_isolated_en", "short_natural_en", "cv6_short_ru",
                     "cv6_medium_ru", "cv6_medium_en", "mixed_read_nc",
                     "mixed_natural_proxy_nc", "noise", "live_short", "live_long"):
            grouped[label].append(r)
    return [r["id"] for label in sorted(grouped)
            for r in sorted(grouped[label], key=lambda r: rank(r["id"]))[:2]]


def paced_stream(pcm, make_session):
    """Поступление PCM в реальном времени, GPU-декодирование на основном потоке.

    После release новых пользовательских сэмплов нет. Добавляется лишь тот же
    синтетический PAD, что в offline. Producer может кормить поток во время step.
    """
    import numpy as np
    session = make_session()
    start = time.perf_counter()
    wake = threading.Event()
    stop = threading.Event()
    state = dict(release=None, error=None, max_feed_lag_ms=0., frames=0)
    def feed():
        try:
            session.feed(np.zeros(PAD, np.float32))
            wake.set()
            for offset in range(0, len(pcm), STREAM_CHUNK):
                chunk = pcm[offset:offset+STREAM_CHUNK]
                due = start + (offset+len(chunk))/RATE
                if stop.wait(max(0., due-time.perf_counter())):
                    return
                state["max_feed_lag_ms"] = max(state["max_feed_lag_ms"],
                                              (time.perf_counter()-due)*1000)
                session.feed(chunk)
                state["frames"] += len(chunk)
                wake.set()
            state["release"] = time.perf_counter()
            session.feed(np.zeros(PAD, np.float32))
            session.close()
        except Exception as exc:
            state["error"] = type(exc).__name__
        finally:
            wake.set()

    producer = threading.Thread(target=feed, daemon=True)
    producer.start()
    deltas, first, max_step = [], None, 0.
    try:
        # A step is cooperative. A timeout is a technical failure, not empty.
        deadline = start + len(pcm)/RATE + 90
        while not session.done:
            if state["error"]:
                raise RuntimeError("Ошибка подачи аудио: " + state["error"])
            if time.perf_counter() > deadline:
                raise TimeoutError("Не завершилась потоковая сессия")
            wake.wait(.01)
            wake.clear()
            step_start = time.perf_counter()
            chunks = session.step()
            now = time.perf_counter()
            max_step = max(max_step, (now-step_start)*1000)
            deltas.extend(chunks)
            if first is None and tokens("".join(deltas)):
                first = now
        end = time.perf_counter()
        if state["error"] or state["release"] is None or state["frames"] != len(pcm):
            raise RuntimeError("Неполный поток")
        return "".join(deltas), dict(
            release_to_final_ms=round(max(0., end-state["release"])*1000, 3),
            first_text_ms=None if first is None else round((first-start)*1000, 3),
            text_before_release=first is not None and first < state["release"],
            max_feed_lag_ms=round(state["max_feed_lag_ms"], 3),
            max_step_ms=round(max_step, 3))
    finally:
        stop.set()
        producer.join()
        # Не использовать сессию повторно после ошибки.
        if not session.done:
            session.cancel()


def stream_summary(rows):
    if not rows:
        return None
    def percentile(key, p):
        values = sorted(r["timing"][key] for r in rows if r["timing"][key] is not None)
        return values[max(0, math.ceil(len(values)*p)-1)] if values else None
    return dict(n=len(rows), metrics={arm: summarize([r["scores"][arm] for r in rows])
                                     for arm in ("baseline", ARM, "stream")},
                release_p50_ms=percentile("release_to_final_ms", .5),
                release_p95_ms=percentile("release_to_final_ms", .95),
                first_text_p50_ms=percentile("first_text_ms", .5),
                first_text_count=sum(r["timing"]["first_text_ms"] is not None for r in rows),
                before_release=sum(r["timing"]["text_before_release"] for r in rows),
                max_feed_lag_ms=max(r["timing"]["max_feed_lag_ms"] for r in rows))


def swap_bytes():
    """Системный swap на Mac — контекст нагрузки, не расход одной модели."""
    try:
        s = subprocess.check_output(["sysctl", "-n", "vm.swapusage"], text=True, timeout=3)
        m = re.search(r"used\s*=\s*([0-9.]+)([KMG])", s)
        if m:
            return round(float(m[1]) * 1024**{"K": 1, "M": 2, "G": 3}[m[2]])
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def run(args):
    prior, out = args.prior.expanduser().resolve(), resolve_report_path(args.output)
    if out == prior or out.is_relative_to(prior) or prior.is_relative_to(out):
        raise ValueError("Нужен отдельный каталог отчёта")
    manifest, old = frozen(prior)
    records = manifest["records"]
    versions = fingerprint_versions()
    out.mkdir(parents=True, exist_ok=True)
    # Проверить все файлы до скачивания и загрузки модели.
    for r in records:
        x = read_audio(Path(r["path"]), r["sha256"])
        _, flat = production_pcm(x)
        if flat != old[r["id"]]["flat"]:
            raise ValueError("Расхождение с прежним PCM-фильтром")
    spec, path = prepare_model(out, args.revision)
    names = ("course_stt_nemotron.py", "course_stt_quality.py", "course_stt_signal_context.py",
             "course_qwen_smoke.py", "course_qwen_mask_audit.py", "course_qwen_runtime.py", "qwen_language_mask.py")
    identity = dict(model=spec, versions=versions, baseline_sha=file_sha(prior/"share.json"),
                    manifest_sha=file_sha(prior/"manifest.LOCAL.json"),
                    code={n: file_sha(Path(__file__).with_name(n)) for n in names},
                    input_pad=PAD, stream_delay_ms=DELAY_MS)
    p = out/"fingerprint.json"
    if p.exists() and get(p) != identity:
        raise ValueError("Изменились веса, окружение, код или панель; новый --output")
    atomic(p, identity)
    existing = out/"share.json"
    if existing.exists():
        saved = get(existing)
        if saved.get("complete") and saved.get("identity") == identity:
            print("Прогон уже завершён. Передай только:", existing, flush=True)
            return
    # Загрузка ровно одного checkpoint. Никакого Qwen в памяти.
    # Хэшированный old baseline уже доступен локально.
    cases = []
    memory = dict(swap_before_bytes=swap_bytes())
    model = mx = None
    load_ms = None
    def ensure_model():
        nonlocal model, mx, load_ms
        if model is None:
            model, mx, load_ms = load_decoder(path)
            print(f"Nemotron BF16, auto, загрузка {load_ms} мс", flush=True)
    for i, r in enumerate(records):
        rid = r["id"]
        f = out/"records"/(rid+".json")
        if f.exists():
            c = get(f)
            if c["fingerprint"] != identity or c["sha256"] != r["sha256"] or c["id"] != rid:
                raise ValueError("Несовместимая запись возобновления")
            if (set(c["scores"]) != {"baseline", ARM}
                    or c["scores"]["baseline"] != old[rid]["scores"]["baseline"]):
                raise ValueError("Изменён Qwen baseline или неполный результат")
        else:
            x = read_audio(Path(r["path"]), r["sha256"])
            ensure_model()
            row, sig, flat = decode_offline(x, lambda pcm: model.generate(pcm, language="auto").text)
            # Эталон используется только после получения транскрипции.
            scored = score({**r, "seconds": sig["seconds"]}, row)
            if any(not math.isclose(sig[k], old[rid]["signal"][k], rel_tol=1e-5, abs_tol=1e-7)
                   for k in sig):
                raise ValueError("Расхождение метрик входного PCM")
            c = dict(id=rid, sha256=r["sha256"], fingerprint=identity, flat=flat, signal=sig,
                     scores={"baseline": old[rid]["scores"]["baseline"], ARM: scored})
            atomic(out/"transcripts.LOCAL"/(rid+".json"),
                   dict(reference=r["reference"], hypothesis=row["text"]))
            atomic(f,c)
        cases.append(c)
        if (i+1)%10 == 0 or i+1 == len(records):
            print(f"Nemotron offline: {i+1}/{len(records)}", flush=True)
    metrics = groups(cases)
    verdict = screen(metrics)
    by_id = {c["id"]: c for c in cases}
    flats = {c["id"]: c["flat"] for c in cases}
    selected = stream_ids([{**r, "seconds": by_id[r["id"]]["signal"]["seconds"]} for r in records], flats)
    streams = []
    def report(complete):
        limits = [
            "Ранее изученная панель; нет независимой приёмки. Не меняет рабочий STT.",
            "Qwen baseline исторический на том же PCM; его время не измерено в текущем сеансе.",
            "Только auto. Unified не возвращает языковой тег: outside_pair не сопоставим.",
            "Общий flat-фильтр и фильтр письменности; они не устанавливают язык фразы.",
            "Испанский вне профиля: оценивается необработанная транскрипция, не принудительная замена.",
            "Поток — дозированное воспроизведение PCM, не проверка полного тракта Svelte/микрофона.",
            "Память и время загрузки относятся к текущему процессу; при возобновлении часть работы была в предыдущем.",
            "Клипы >60 с Unified обрабатывает окнами по собственному API; это не полный контекст.",
        ]
        memory.update(swap_after_bytes=swap_bytes())
        if mx is not None:
            memory.update(mlx_peak_bytes=int(mx.get_peak_memory()),
                          rss_peak_bytes=int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss))
        def public(c):
            return {k:c[k] for k in ("id","flat","signal","scores")}
        result = dict(complete=complete, identity=identity, platform=platform.machine(),
                      load_ms=load_ms, memory=memory, protocol=manifest["protocol"],
                      counts=dict(Counter(r["subset"] for r in records)),
                      metrics=metrics, decision=verdict,
                      per_record=[public(c) for c in cases],
                      stream=dict(selected=selected, delay_ms=DELAY_MS, rows=streams,
                                  summary=stream_summary(streams),
                                  status=("stopped_by_offline_gate" if verdict["status"]=="stop"
                                          else "complete" if selected and len(streams)==len(selected)
                                          else "insufficient" if not selected
                                          else "pending")), limits=limits)
        atomic(out/"share.json", result)
    report(False)
    print("Офлайн-решение:", json.dumps(verdict, ensure_ascii=False), flush=True)
    if verdict["status"] == "stream_probe_allowed":
        for r in records:
            rid = r["id"]
            if rid not in selected:
                continue
            f = out/"stream"/(rid+".json")
            if f.exists():
                item = get(f)
                if item["fingerprint"] != identity or item["id"] != rid:
                    raise ValueError("Несовместимое возобновление потока")
            else:
                ensure_model()
                pcm, flat = production_pcm(read_audio(Path(r["path"]), r["sha256"]))
                assert not flat
                text, timing = paced_stream(pcm, lambda: model.create_streaming_session(
                    language="auto", transcription_delay_ms=DELAY_MS))
                row = row_from_text(text, timing["release_to_final_ms"], PAD)
                item = dict(id=rid, fingerprint=identity, timing=timing,
                            scores={a:by_id[rid]["scores"][a] for a in ("baseline", ARM)})
                item["scores"]["stream"] = score({**r, "seconds": by_id[rid]["signal"]["seconds"]}, row)
                atomic(out/"transcripts.LOCAL"/(rid+"-stream.json"),
                       dict(hypothesis=row["text"]))
                atomic(f, item)
            streams.append({k:item[k] for k in ("id","timing","scores")})
            report(False)
            print(f"Nemotron поток: {len(streams)}/{len(selected)}", flush=True)
    report(True)
    print("Передай только:", out/"share.json", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prior", type=Path, default=DEFAULT_PRIOR)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--revision", help="Явный полный SHA HF; иначе закрепить при первом запуске")
    args = parser.parse_args()
    run(args)


if __name__ == "__main__":
    main()
