#!/usr/bin/env python3
"""Отдельная локальная примерка голоса Qwen3-TTS. Не запускает репетитора."""
import argparse
import hashlib
from importlib.metadata import version
import json
import math
import os
from pathlib import Path
import platform
import resource
from statistics import median
import sys
import time
import wave

from report_paths import new_report_path, resolve_report_path

MAX_TOKENS = 512
MODELS = {
    "design": "mlx-community/Qwen3-TTS-12Hz-1.7B-VoiceDesign-8bit",
    "0.6b": "mlx-community/Qwen3-TTS-12Hz-0.6B-Base-8bit",
    "1.7b": "mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit",
}
REFERENCE = (
    "Привет! Давай начнём с простого. Не торопись, у тебя всё получится. "
    "Я буду объяснять спокойно и понятно, шаг за шагом."
)
COMMON_STYLE = (
    "Natural adult male voice, fluent neutral Russian and clear standard English. "
    "Speak like a kind, patient language tutor in a private conversation. "
    "Natural breathing, expressive but restrained, precise articulation, conversational pauses. "
    "No theatrical acting, advertising, exaggerated bass, whispering, or robotic cadence."
)
DEFAULT_STYLES = ("warm", "clear", "lively")
NEUTRAL_CLEAR_STYLE = COMMON_STYLE + (
    " Exceptionally clear, gentle and attentive. Calm, matter-of-fact and composed; "
    "neutral conversational affect, understated warmth, relaxed natural speech. "
    "No smiling or sing-song delivery, no exaggerated encouragement, no forced low register. "
    "Keep the natural speaking tempo, full consonants and vowels, and meaningful intonation."
)
STYLES = {
    "warm": COMMON_STYLE + " Warm, rounded medium-low pitch, relaxed, soft and reassuring.",
    "clear": COMMON_STYLE + " Medium pitch, exceptionally clear yet gentle, friendly and attentive.",
    "lively": COMMON_STYLE + " Warm conversational medium pitch, subtly playful and engaged, never hurried.",
    # Pitch targets are descriptive, not calibrated pitch-shift controls.
    "clear-neutral-10": NEUTRAL_CLEAR_STYLE + (
        " Slightly lower than a normal medium speaking pitch (roughly ten percent); "
        "natural medium-low register, light resonance, not deep or chesty."
    ),
    "clear-neutral-15": NEUTRAL_CLEAR_STYLE + (
        " A moderately lowered speaking pitch (roughly fifteen percent below medium); "
        "comfortable medium-low register, still light and clear, never boomy or gravelly."
    ),
}
# Keep the selected prompt, pitch description and seed; adjust only emotional emphasis.
STYLES["clear-neutral-10-calm"] = STYLES["clear-neutral-10"] + (
    " Make the emotional emphasis only a little more restrained: subtly gentler expressive peaks, "
    "while keeping a friendly, attentive, natural conversational tone. "
    "Keep the same speaking register, resonance, tempo and intelligible natural prosody; "
    "do not make the voice flat, cold or monotonous."
)
# A direct register description, rather than a relative pitch request.
# The targets are approximate descriptions of an original voice, not an F0 control.
LOW_CLEAR_STYLE = COMMON_STYLE + (
    " Naturally low-pitched adult male voice with a smooth, rounded, grounded timbre. "
    "Relaxed, close, quiet conversational delivery, subtle warmth and very restrained emotional emphasis. "
    "Speak gently and matter-of-factly, with small natural pitch movements and settled phrase endings. "
    "Clear, effortless articulation at a normal unhurried conversational tempo. "
    "Not stern, sleepy, breathy, gravelly, booming, or a radio announcer."
)
STYLES["clear-low"] = LOW_CLEAR_STYLE + (
    " A naturally soft low baritone, with a resting speaking pitch around 110–120 Hz, "
    "comfortable low-mid resonance and no bright high-pitched edge."
)
STYLES["clear-low-deep"] = LOW_CLEAR_STYLE + (
    " A naturally deeper but gentle baritone, with a resting speaking pitch around 95–105 Hz. "
    "Rounded mellow resonance, never forced downward, with clear consonants and no artificial bass."
)
CLEAR_REFINEMENTS = (
    "clear-neutral-10", "clear-neutral-15", "clear-neutral-10-calm",
    "clear-low", "clear-low-deep",
)
# Own synthetic examples, no learner data, scoring keys or course files.
# Mixed turns remain one input, not split into Russian/English by the harness.
CASES = (
    ("ru_short", "Russian", "Верно!", 1.0),
    ("en_short", "English", "Hello!", 1.0),
    ("ru_encouragement", "Russian", "Всё верно. Попробуем ещё раз. Не торопись, у тебя получается.", 1.0),
    ("ru_phonology", "Russian", "Если не получается, не нужно торопиться. Давай разберёмся, что произошло.", 1.0),
    ("ru_stress", "Russian", "Закрой дверь на замок. На холме стоит старый замок. Это разные значения.", 1.0),
    ("en_phrase", "English", "Nice to meet you. What is your name?", 1.0),
    ("en_homograph", "English", "I live in London. This is a live lesson.", 1.0),
    ("en_contrasts", "English", "Three. Tree. Ship. Sheep. West. Vest. Think. This.", 1.0),
    ("en_spelling", "English", "M. I. A.", 1.0),
    ("en_numbers", "English", "Thirteen. Thirty. Fourteen. Forty. One hundred.", 1.0),
    ("mixed_example", "auto", "Отлично! Скажи по-английски: I live in Berlin. Теперь попробуй сам.", 1.0),
    ("mixed_grammar", "auto", "I'm — это сокращение от I am. После she мы говорим is. Повтори за мной: She is happy.", 1.0),
    ("mixed_question", "auto", "Ты сказал I don't understand. Это хорошая фраза. Could you repeat that, please?", 1.0),
    ("en_slow_request", "English", "Nice to meet you. What is your name?", 0.8),
)


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path, data):
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def reference_from_design(directory, candidate):
    """Use only the selected, unchanged audition recording and its exact script."""
    directory = Path(directory).resolve()
    report = json.loads((directory / "report.json").read_text(encoding="utf-8"))
    if report.get("schema_version") != 1 or report.get("mode") != "design":
        raise ValueError("Нужен отчёт стадии design.")
    chosen = [r for r in report["results"] if r["id"] == candidate and r.get("status") == "generated"]
    if len(chosen) != 1:
        raise ValueError("Выбранный голос не был успешно сгенерирован.")
    row = chosen[0]
    expected = f"{candidate}.wav"
    path = directory / expected
    if row["file"] != expected or row["text"] != REFERENCE or not path.is_file():
        raise ValueError("Отсутствует оригинальный эталон с точным текстом.")
    if not path.resolve().is_relative_to(directory) or sha256(path) != row["sha256"]:
        raise ValueError("Эталон изменён после создания.")
    return path, row["text"], row["sha256"]


def timing_summary(chunks, finish, rate):
    """Times are relative to generation start, after actual PCM materialization."""
    if not chunks or rate <= 0 or not math.isfinite(finish):
        raise ValueError("Нет звуковых блоков или некорректное время.")
    previous = 0.0
    played = 0.0
    first = chunks[0][0]
    buffer_deficit = 0.0
    for arrival, samples in chunks:
        if not math.isfinite(arrival) or arrival < previous or samples <= 0:
            raise ValueError("Некорректная последовательность блоков.")
        # Extra silence/buffer needed for gap-free playback if starting at first block.
        buffer_deficit = max(buffer_deficit, arrival - first - played)
        previous = arrival
        played += samples / rate
    if finish < previous:
        raise ValueError("Некорректное время завершения.")
    return {
        "first_audio_ms": round(first * 1000, 1),
        "wall_s": round(finish, 4),
        "audio_s": round(played, 4),
        "rtf": round(finish / played, 4),
        "realtime_x": round(played / finish, 4) if finish > 0 else None,
        "chunks": len(chunks),
        "max_interchunk_ms": round(max((b[0] - a[0] for a, b in zip(chunks, chunks[1:])), default=0) * 1000, 1),
        "estimated_extra_buffer_ms": round(buffer_deficit * 1000, 1),
    }


def memory_gib(mx):
    fn = getattr(mx, "get_peak_memory", None)
    if fn is None:
        fn = getattr(getattr(mx, "metal", None), "get_peak_memory", None)
    return round(fn() / 1024**3, 3) if callable(fn) else None


def load_local_model(model_id, revision, download, report):
    # The only optional network operation is an explicitly requested HF download.
    os.environ["HF_HUB_OFFLINE"] = "0" if download else "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "0" if download else "1"
    from huggingface_hub import snapshot_download
    started = time.perf_counter()
    snapshot = Path(snapshot_download(repo_id=model_id, revision=revision, local_files_only=not download)).resolve()
    report["snapshot_seconds"] = round(time.perf_counter() - started, 3)
    report["revision"] = snapshot.name
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    import mlx.core as mx
    import numpy as np
    from mlx_audio.tts.utils import load_model
    start = time.perf_counter()
    model = load_model(str(snapshot))
    report["model_load_seconds"] = round(time.perf_counter() - start, 3)
    return model, mx, np


def generate(model, mx, np, *, text, language, speed, stream, interval, seed, instruct=None, reference=None):
    if (instruct is None) == (reference is None):
        raise ValueError("Выбери создание голоса или синтез по эталону.")
    mx.random.seed(seed)
    options = dict(text=text, lang_code=language, speed=speed, stream=stream,
                   streaming_interval=interval, max_tokens=MAX_TOKENS)
    if reference is not None:
        # Base: no preset speaker or style prompt, exact recording and transcript.
        options.update(ref_audio=str(reference[0]), ref_text=reference[1])
    else:
        options["instruct"] = instruct
    blocks, arrivals = [], []
    rate = None
    start = time.perf_counter()
    for result in model.generate(**options):
        sample_rate = int(result.sample_rate)
        if not 8000 <= sample_rate <= 96000 or (rate is not None and rate != sample_rate):
            raise ValueError("Частота PCM изменилась или некорректна.")
        rate = sample_rate
        # MLX is lazy: time only when the waveform has actually been evaluated.
        mx.eval(result.audio)
        chunk = np.asarray(result.audio, dtype=np.float32).reshape(-1).copy()
        if not chunk.size:
            continue
        if not np.isfinite(chunk).all():
            raise ValueError("Не конечные значения PCM.")
        arrivals.append((time.perf_counter() - start, int(chunk.size)))
        blocks.append(chunk)
    finish = time.perf_counter() - start
    if not blocks:
        raise ValueError("Модель не выдала PCM.")
    audio = np.concatenate(blocks)
    peak = float(np.max(np.abs(audio)))
    rms = float(np.sqrt(np.mean(audio.astype(np.float64) ** 2)))
    if peak < 0.001 or rms < 0.0001:
        raise ValueError("Модель вернула практически тишину.")
    metrics = timing_summary(arrivals, finish, rate)
    metrics.update(sample_rate=rate, peak=round(peak, 6), rms=round(rms, 6),
                   clipped_fraction=round(float(np.mean(np.abs(audio) > 1)), 8),
                   peak_mlx_gib=memory_gib(mx))
    return np.rint(np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes(), rate, metrics


def write_wav(path, pcm, rate):
    with wave.open(str(path), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(rate)
        file.writeframes(pcm)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    design = sub.add_parser("design", help="Создать варианты голоса")
    compare = sub.add_parser("compare", help="Измерить одну Base-модель на выбранном голосе")
    for command in (design, compare):
        command.add_argument("--output", type=Path)
        command.add_argument("--download", action="store_true", help="Явно разрешить скачать один снимок с Hugging Face")
        command.add_argument("--revision", help="Ревизия выбранной модели (для воспроизводимого повторения)")
        command.add_argument("--seed", type=int, default=2026)
    design.add_argument("--candidate", choices=tuple(STYLES), action="append",
                        help="По умолчанию warm, clear, lively; clear-neutral-* и clear-low* — уточнения clear")
    compare.add_argument("--design-dir", type=Path, required=True)
    compare.add_argument("--candidate", required=True, choices=tuple(STYLES))
    compare.add_argument("--size", required=True, choices=("0.6b", "1.7b"))
    compare.add_argument("--interval", type=float, default=0.32, help="Длина поточного блока, секунды")
    compare.add_argument("--case", action="append", choices=[row[0] for row in CASES], help="По умолчанию вся фиксированная панель")
    args = parser.parse_args()
    if not 0 <= args.seed < 2**31 - 100:
        parser.error("Seed вне диапазона")
    if args.mode == "compare" and not 0.08 <= args.interval <= 2:
        parser.error("Интервал должен лежать в 0.08–2 с.")
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        parser.error("Стенд рассчитан на Mac Apple Silicon.")

    reference = None
    if args.mode == "compare":
        reference = reference_from_design(args.design_dir, args.candidate)
        model_id = MODELS[args.size]
        selected = set(args.case or [row[0] for row in CASES])
        cases = [(cid, text, lang, speed, None) for cid, lang, text, speed in CASES if cid in selected]
    else:
        model_id = MODELS["design"]
        selected = set(args.candidate or DEFAULT_STYLES)
        cases = [(cid, REFERENCE, "Russian", 1.0, style) for cid, style in STYLES.items() if cid in selected]
    output = resolve_report_path(args.output or new_report_path("qwen-tts-" + args.mode, ""))
    output.mkdir(parents=True, exist_ok=False)
    report_path = output / "report.json"
    print(f"Отчёт: {output}", flush=True)
    report = {"schema_version": 1, "mode": args.mode, "status": "in_progress",
              "scope": "synthetic_audio_quality_requires_listening_not_learner_pronunciation",
              "model": model_id, "requested_revision": args.revision, "download_allowed": args.download,
              "mlx_audio": version("mlx-audio"), "mlx": version("mlx"),
              "platform": platform.platform(), "seed": args.seed, "max_tokens": MAX_TOKENS, "results": [],
              "streaming": args.mode == "compare", "streaming_interval": getattr(args, "interval", None)}
    if reference:
        report["reference"] = {"candidate": args.candidate, "sha256": reference[2], "text": reference[1]}
    write_json(report_path, report)
    try:
        model, mx, np = load_local_model(model_id, args.revision, args.download, report)
        write_json(report_path, report)
        if reference:
            print("Прогрев (не входит в медиану):", flush=True)
            _, _, warmup = generate(model, mx, np, text="Hello! Let's begin.", language="English", speed=1,
                                     stream=True, interval=args.interval, seed=args.seed, reference=reference)
            report["warmup"] = warmup
            write_json(report_path, report)
        # Preserve panel order and seed even when a subset is selected.
        ids = list(STYLES) if args.mode == "design" else [row[0] for row in CASES]
        for cid, text, language, speed, style in cases:
            # Same seed and text for paired speed and clear-style probes.
            seed_id = "en_phrase" if cid == "en_slow_request" else cid
            if args.mode == "design" and cid in CLEAR_REFINEMENTS:
                seed_id = "clear"
            row = {"id": cid, "text": text, "language": language, "requested_speed": speed,
                   "seed": args.seed + 1 + ids.index(seed_id)}
            if style:
                row["instruct"] = style
            print(f"{cid}: синтез...", flush=True)
            try:
                pcm, rate, metrics = generate(
                    model, mx, np, text=text, language=language, speed=speed, stream=bool(reference),
                    interval=getattr(args, "interval", 0.32), seed=row["seed"], instruct=style, reference=reference)
                name = cid + ".wav"
                write_wav(output / name, pcm, rate)
                row.update(status="generated", file=name, sha256=sha256(output / name), **metrics)
                print(f"{cid}: {metrics['first_audio_ms']:.0f} мс до первого блока; "
                      f"{metrics['realtime_x']:.2f}× real-time", flush=True)
            except Exception as exc:
                row.update(status="failed", error=f"{type(exc).__name__}: {exc}")
                print(f"{cid}: {row['error']}", file=sys.stderr, flush=True)
            report["results"].append(row)
            write_json(report_path, report)
        successful = [r for r in report["results"] if r["status"] == "generated"]
        report["status"] = "generated" if len(successful) == len(cases) else "failed"
        report["generated_count"] = len(successful)
        report["case_count"] = len(cases)
        report["peak_mlx_gib"] = memory_gib(mx)
        # Darwin ru_maxrss is in bytes; this is only this process, not the whole Mac.
        report["peak_process_rss_gib"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024**3, 3)
        if successful:
            report["median_first_audio_ms"] = median(r["first_audio_ms"] for r in successful)
            report["aggregate_realtime_x"] = round(sum(r["audio_s"] for r in successful) /
                                                    max(sum(r["wall_s"] for r in successful), 1e-9), 3)
        timings = {r["id"]: r["audio_s"] for r in successful}
        if "en_phrase" in timings and "en_slow_request" in timings:
            report["requested_slow_duration_ratio"] = round(timings["en_slow_request"] / timings["en_phrase"], 3)
        write_json(report_path, report)
        print(f"Готово: {len(successful)}/{len(cases)} WAV; {report_path}", flush=True)
        return 0 if report["status"] == "generated" else 1
    except (Exception, KeyboardInterrupt) as exc:
        report.update(status="failed", error=f"{type(exc).__name__}: {exc}")
        write_json(report_path, report)
        print(report["error"], file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
