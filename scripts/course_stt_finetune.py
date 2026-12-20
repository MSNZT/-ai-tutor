#!/usr/bin/env python3
"""Изолированная инженерная проверка LoRA Qwen (не кандидат для продукта).

Только официальный train CV6 EN; проверочные записи никогда не обучают модель.
Без установки зависимостей, сетевых запросов, изменения runtime и базовых весов.
"""
import argparse
from collections import Counter
import csv
import hashlib
import importlib.metadata
import io
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import resource
import subprocess
import sys
import tarfile
import time
import wave

from course_qwen_runtime import REPO, REVISION, VERSIONS, RATE
from report_paths import REPORTS, new_report_path, resolve_report_path

CV6_ROOT = Path.home() / "ai-tutor-validation/stt-cv6-ru-en"
EN_ARCHIVE = Path.home() / "Downloads/1797014606409-sps-corpus-6.0-2026-12-04-en.tar.gz"
AUDIT = REPORTS / "stt-quality-v1/manifest.LOCAL.json"
SEED = "cv6-en-lora-smoke-v1"
RANK = 8
LAST_LAYERS = 8
TARGETS = ("q_proj", "k_proj", "v_proj", "o_proj")
MAX_SECONDS = 8
STEPS = 2
ADAPTER_FORMAT = "ai-tutor-mlx-lora-v1"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, obj):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def index_tables(tf, members):
    """Только явное назначение split; не используем unassigned/pending."""
    rows = {}
    counts = Counter()
    for member in sorted(members, key=lambda x: x.offset):
        if not member.name.lower().endswith(".tsv"):
            continue
        if member.size > 64 * 1024 * 1024:
            raise ValueError("Слишком большая таблица CV6")
        stem = PurePosixPath(member.name).stem.lower()
        with tf.extractfile(member) as f:
            table = csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig", newline=""), delimiter="\t")
            for row in table:
                split = (row.get("split") or "").strip().lower()
                if stem in {"train", "dev", "test"}:
                    if split and split != stem:
                        raise ValueError("Конфликт split в официальном TSV")
                    split = stem
                if split not in {"train", "dev", "test"}:
                    continue
                filename = (row.get("audio_file") or row.get("path") or "").strip()
                if not filename:
                    raise ValueError("В CV6 потеряно имя аудио")
                name = PurePosixPath(filename).name
                text = (row.get("transcription") or row.get("sentence") or "").strip()
                client = (row.get("client_id") or "").strip()
                item = dict(name=name, text=text, client=client, split=split)
                try:
                    item["seconds"] = float(row.get("duration_ms") or 0) / 1000
                except ValueError:
                    item["seconds"] = 0.
                if name in rows and any(rows[name][k] != item[k] for k in ("split", "text", "client")):
                    raise ValueError("Конфликт дубликата аудио в CV6")
                rows[name] = item
    counts.update(r["split"] for r in rows.values())
    return rows, dict(counts)


def usable_en(text):
    # Не правим эталон, а исключаем ремарки и неполные разметки.
    return (0 < len(text) <= 180 and bool(re.search("[A-Za-z]", text))
            and not any(c in text for c in "[]<>{}\\\n\r")
            and all(ord(c) < 128 or c in "’‘“”–—…" for c in text))


def encode_pcm(payload, max_seconds=MAX_SECONDS):
    # Декодируем не больше заданного окна + запас; длинный текст не обрезаем.
    result = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", "pipe:0", "-vn", "-map", "0:a:0",
         "-t", str(max_seconds + .1), "-ac", "1", "-ar", str(RATE), "-f", "s16le", "pipe:1"],
        input=payload, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, timeout=30)
    return result.stdout


def pcm_wave(path, pcm):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)


def prepare(archive, cv6, audit, output, *, limit=32, speaker_cap=2):
    refs = read_json(cv6 / "references.json")
    en_test = {r["source_file"] for r in refs if r.get("language") == "en"
               and r.get("source") == "common_voice_spontaneous_6.0"}
    if len(en_test) != 398:
        raise ValueError("Не найдена зафиксированная панель CV6 EN (398)")
    verified = read_json(audit)["records"]
    if not verified or not any(r.get("subset") == "holdout" for r in verified):
        raise ValueError("Нет независимой панели STT: manifest.LOCAL.json")
    forbidden = {r["sha256"] for r in refs + verified}
    old_ids = {r["id"] for r in refs + verified}
    old_groups = {str(r.get("group")) for r in verified if r.get("group")}
    # NPY-панели хешируются по файлу, WAV — по PCM. Сравнение PCM для NPY тоже.
    import numpy as np
    for row in verified:
        path = Path(row["path"])
        if path.suffix == ".npy":
            raw = path.read_bytes()
            if sha(raw) != row["sha256"]:
                raise ValueError("Контрольный NPY изменён")
            x = np.load(io.BytesIO(raw), allow_pickle=False)
            if x.ndim != 1 or not np.isfinite(x).all():
                raise ValueError("Некорректный контрольный NPY")
            forbidden.add(sha(np.clip(np.rint(x * 32768), -32768, 32767).astype("<i2").tobytes()))
    out_audio = output / "audio"
    out_audio.mkdir()
    with archive.open("rb") as f:
        archive_sha = hashlib.file_digest(f, "sha256").hexdigest()
    frozen_source = read_json(cv6 / "sources.json")
    if archive_sha != frozen_source.get("en", {}).get("sha256"):
        raise ValueError("Хеш архива не совпадает с исходным CV6 EN")
    stats = Counter()
    with tarfile.open(archive, "r:*") as tf:
        members = [m for m in tf.getmembers() if m.isfile()]
        rows, counts = index_tables(tf, members)
        expected = {r["name"] for r in rows.values() if r["split"] == "test"}
        if expected != en_test:
            raise ValueError("Архив не совпадает с ранее использованным CV6 EN test")
        blocked_clients = {r["client"] for r in rows.values() if r["split"] in ("dev", "test")}
        audio = {}
        for m in members:
            base = PurePosixPath(m.name).name
            if base not in rows:
                continue
            if base in audio:
                raise ValueError("Неоднозначное имя аудио CV6")
            audio[base] = m
        eligible = []
        for r in rows.values():
            if r["split"] != "train":
                continue
            if not r["client"] or r["client"] in blocked_clients or r["client"] in old_groups:
                stats["excluded_speaker"] += 1
                continue
            if not usable_en(r["text"]) or not math.isfinite(r["seconds"]) or not .25 <= r["seconds"] <= MAX_SECONDS:
                stats["excluded_text_or_length"] += 1
                continue
            if r["name"] not in audio:
                raise ValueError("Отсутствует train-аудио CV6")
            if "cv6-en-" + sha(r["name"].encode())[:18] in old_ids:
                stats["excluded_id"] += 1
                continue
            eligible.append(r)
        # Ограничиваем вклад диктора, декодируем в порядке tar.
        eligible.sort(key=lambda r: (r["seconds"] > 3.5, len(r["text"].split()) > 4,
                                    sha((SEED + r["name"]).encode())))
        chosen, per_client = [], Counter()
        for r in eligible:
            if per_client[r["client"]] >= speaker_cap:
                continue
            per_client[r["client"]] += 1
            chosen.append(r)
            if len(chosen) == limit:
                break
        accepted = []
        seen = set()
        for r in sorted(chosen, key=lambda x: audio[x["name"]].offset):
            member = audio[r["name"]]
            if member.size > 8 * 1024 * 1024:
                stats["excluded_file_size"] += 1
                continue
            with tf.extractfile(member) as f:
                pcm = encode_pcm(f.read())
            digest = sha(pcm)
            seconds = len(pcm) / (2 * RATE)
            if len(pcm) % 2 or not .25 <= seconds <= MAX_SECONDS or digest in forbidden or digest in seen:
                stats["excluded_pcm"] += 1
                continue
            x = np.frombuffer(pcm, dtype="<i2")
            if np.ptp(x.astype(np.int32)) < 100:
                stats["excluded_flat"] += 1
                continue
            seen.add(digest)
            uid = "train-cv6-en-" + sha(r["name"].encode())[:18]
            path = out_audio / (uid + ".wav")
            pcm_wave(path, pcm)
            accepted.append(dict(id=uid, audio=str(path), sha256=digest, seconds=seconds,
                                 text=r["text"], language="en", split="train",
                                 source="common_voice_spontaneous_6.0", license="CC0-1.0",
                                 source_file=r["name"], group=sha(r["client"].encode())))
        # Smoke на реальных коротких репликах разных дикторов. Остальные не используются.
        accepted.sort(key=lambda r: (r["seconds"] > 3.5, sha((SEED + r["id"]).encode())))
        selected, groups = [], set()
        for r in accepted:
            if r["group"] not in groups:
                selected.append(r)
                groups.add(r["group"])
            if len(selected) == 4:
                break
    write_json(output / "data-summary.json", dict(archive_sha256=archive_sha, split_counts=counts,
               eligible=len(eligible), prepared=len(accepted), smoke=len(selected), exclusions=dict(stats)))
    if len(selected) != 4:
        raise ValueError("Недостаточно независимых коротких train-записей CV6 EN")
    write_json(output / "train.LOCAL.json", accepted)
    write_json(output / "smoke.LOCAL.json", selected)
    print(f"CV6 EN: {counts}; подготовлено {len(accepted)}, для smoke: {len(selected)}", flush=True)


def validate_prepared(output, cv6):
    """Повторный smoke на уже подготовленной локальной панели, без чтения tar."""
    summary = read_json(output / "data-summary.json")
    previous = read_json(output / "share.json")
    if (previous.get("revision") != REVISION or previous.get("purpose") != "engineering_smoke"
            or previous.get("status") not in {"blocked", "prepared_only", "incomplete"}
            or previous.get("data") != summary):
        raise ValueError("Нет незавершённого ранее подготовленного smoke")
    if summary.get("archive_sha256") != read_json(cv6 / "sources.json").get("en", {}).get("sha256"):
        raise ValueError("Источник ранее подготовленного CV6 изменён")
    rows = read_json(output / "train.LOCAL.json")
    smoke = read_json(output / "smoke.LOCAL.json")
    if not 4 <= len(rows) <= 32 or len(rows) != summary.get("prepared") or len(smoke) != 4:
        raise ValueError("Некорректный размер подготовленного smoke")
    by_id, digests = {}, set()
    for row in rows:
        path = Path(row["audio"]).resolve()
        expected_id = "train-cv6-en-" + sha(row["source_file"].encode())[:18]
        if (row["id"] != expected_id or row["id"] in by_id or row["sha256"] in digests
                or row["split"] != "train" or row["language"] != "en"
                or row["source"] != "common_voice_spontaneous_6.0" or row["license"] != "CC0-1.0"
                or not usable_en(row["text"]) or not row["group"]
                or path != (output / "audio" / (expected_id + ".wav")).resolve()):
            raise ValueError("Нарушена подготовленная train-панель")
        with wave.open(str(path), "rb") as w:
            if (w.getnchannels(), w.getsampwidth(), w.getframerate()) != (1, 2, RATE):
                raise ValueError("Неверный формат подготовленного WAV")
            pcm = w.readframes(w.getnframes())
        if (sha(pcm) != row["sha256"] or not .25 <= len(pcm) / (2 * RATE) <= MAX_SECONDS
                or len(pcm) / (2 * RATE) != row["seconds"]):
            raise ValueError("Подготовленное аудио изменилось")
        by_id[row["id"]] = row
        digests.add(row["sha256"])
    if (any(by_id.get(r["id"]) != r for r in smoke)
            or len({r["group"] for r in smoke}) != 4):
        raise ValueError("Smoke больше не соответствует четырём train-дикторам")
    return summary


def answer_tokens(prompt_ids, target_ids):
    """Causal LM: логит последнего токена prompt предсказывает первый токен target."""
    if not prompt_ids or len(target_ids) < 2:
        raise ValueError("Пустая последовательность обучения")
    return prompt_ids + target_ids[:-1], len(prompt_ids) - 1, target_ids


def acquire_model():
    import mlx.core as mx
    from mlx_audio.stt.utils import load_model
    from huggingface_hub import snapshot_download
    versions = {k: importlib.metadata.version(k) for k in VERSIONS}
    if versions != VERSIONS:
        raise RuntimeError("Нужны те же версии MLX/Qwen, что в runtime")
    path = Path(snapshot_download(REPO, revision=REVISION, local_files_only=True))
    if path.name != REVISION:
        raise RuntimeError("Не совпадает ревизия Qwen")
    # Ограничиваем кэш; memory limit — не гарантия отсутствия системного swap.
    mx.set_cache_limit(512 * 1024**2)
    mx.set_memory_limit(14 * 1024**3)
    mx.random.seed(42)
    model = load_model(str(path))
    model.eval()
    for method in ("_preprocess_audio", "_build_prompt", "get_audio_features"):
        if not callable(getattr(model, method, None)):
            raise RuntimeError("Несовместимый API MLX Audio: " + method)
    return model, versions


def native_lora_class():
    """LoRA без MLX-LM: базовая линейная проекция остаётся в исходном формате."""
    import mlx.core as mx
    import mlx.nn as nn

    class NativeLoRALinear(nn.Module):
        def __init__(self, base, rank=RANK):
            super().__init__()
            if not isinstance(base, (nn.Linear, nn.QuantizedLinear)):
                raise RuntimeError("Неизвестный тип проекции Qwen")
            out_dim, in_dim = base.weight.shape
            if isinstance(base, nn.QuantizedLinear):
                # Сжатые uint32 веса: scale на группу исходных входных признаков.
                in_dim = base.scales.shape[-1] * base.group_size
                if base.weight.shape[-1] * 32 != in_dim * base.bits:
                    raise RuntimeError("Несовместимая упаковка quantized linear")
            self.linear = base
            bound = 1. / math.sqrt(in_dim)
            self.lora_a = mx.random.uniform(low=-bound, high=bound,
                                            shape=(in_dim, rank), dtype=mx.float32)
            self.lora_b = mx.zeros((rank, out_dim), dtype=mx.float32)
            self._enabled = True

        def __call__(self, x):
            y = self.linear(x)
            if not self._enabled:
                return y
            # FP32 небольшая trainable ветвь; исходные веса не деквантуем.
            delta = (x.astype(mx.float32) @ self.lora_a) @ self.lora_b
            return y + delta.astype(y.dtype)

    return NativeLoRALinear


def inject(model):
    import mlx.core as mx
    from mlx.utils import tree_flatten

    adapter_class = native_lora_class()
    layers = model.model.layers
    if len(layers) < LAST_LAYERS:
        raise RuntimeError("Не найдены слои декодера Qwen")
    model.freeze()
    replaced = 0
    for layer in layers[-LAST_LAYERS:]:
        for name in TARGETS:
            base = getattr(layer.self_attn, name)
            setattr(layer.self_attn, name, adapter_class(base))
            replaced += 1
    model.freeze()
    for layer in layers[-LAST_LAYERS:]:
        for name in TARGETS:
            getattr(layer.self_attn, name).unfreeze(keys=["lora_a", "lora_b"], recurse=False, strict=True)
    params = dict(tree_flatten(model.trainable_parameters()))
    if len(params) != replaced * 2 or not all(k.endswith((".lora_a", ".lora_b")) for k in params):
        raise RuntimeError("Не удалось заморозить базовые веса")
    mx.eval(params)
    return params


def set_adapter_enabled(model, enabled):
    for layer in model.model.layers[-LAST_LAYERS:]:
        for name in TARGETS:
            getattr(layer.self_attn, name)._enabled = enabled


class TrainingSequenceTooLong(RuntimeError):
    """Полная реплика не помещается в ограниченное окно обучения."""


def check_sequence_length(row, length):
    budget = row.get("sequence_budget", 448)
    if type(budget) is not int or not 1<=budget<=768:
        raise ValueError("Недопустимый бюджет токенов обучения")
    if length > budget:
        raise TrainingSequenceTooLong(f"Окно обучения: {length} > {budget}")


def example_layout(model, row):
    import numpy as np
    from course_qwen_smoke import read_audio

    if row["split"] != "train" or row["language"] not in ("en", "ru", "mixed"):
        raise ValueError("Недопустимый пример обучения")
    language = row.get("matrix_language") if row["language"] == "mixed" else row["language"]
    if language not in ("en", "ru"):
        raise ValueError("Не задан матричный язык смешанной разметки")
    audio = np.pad(read_audio(Path(row["audio"]), row["sha256"]), (1600, 1600))
    features, mask, n_audio = model._preprocess_audio(audio)
    prefix = np.asarray(model._build_prompt(int(n_audio), language=None, system_prompt=None)).reshape(-1).tolist()
    tokenizer = model._tokenizer
    lang = {"en": "English", "ru": "Russian"}[language]
    target = tokenizer.encode(f"language {lang}<asr_text>" + row["text"], add_special_tokens=False)
    eos = tokenizer.encode("<|im_end|>", add_special_tokens=False)
    if len(eos) != 1 or int(eos[0]) not in model._eos_token_ids():
        raise RuntimeError("Неожиданный токен конца реплики Qwen")
    ids, start, labels = answer_tokens(prefix, list(target) + list(eos))
    if int(n_audio) <= 0 or sum(t == model.config.audio_token_id for t in ids) != int(n_audio):
        raise RuntimeError("Несовместимое количество аудио-токенов")
    check_sequence_length(row, len(ids))
    return audio, features, mask, n_audio, ids, start, labels


def make_example(model, row):
    import mlx.core as mx
    audio, features, mask, n_audio, ids, start, labels = example_layout(model,row)
    ids_mx = mx.array([ids], dtype=mx.int32)
    # Энкодер и embedding заморожены, вычисляем их вне backward. Шаблон
    # автоязыка совпадает с нейтральным inference: язык есть только в label.
    encoded = model.get_audio_features(features, mask)
    if encoded.ndim == 3 and encoded.shape[0] == 1:
        encoded = encoded[0]
    if encoded.ndim != 2 or encoded.shape[0] != int(n_audio):
        raise RuntimeError("Несовместимая длина аудиопредставления")
    # Только один contiguous блок аудио в реальном prompt. Не используем
    # недокументированный fallback числа placeholder и не обрезаем features.
    positions = [i for i, t in enumerate(ids) if t == model.config.audio_token_id]
    first = positions[0]
    if positions != list(range(first, first + int(n_audio))):
        raise RuntimeError("Неожиданная структура блока аудио в prompt")
    raw_embeds = model.model.embed_tokens(ids_mx)
    embeddings = mx.concatenate((raw_embeds[:, :first, :],
                                 encoded[None].astype(raw_embeds.dtype),
                                 raw_embeds[:, first + int(n_audio):, :]), axis=1)
    mx.eval(embeddings)
    return audio, ids_mx, embeddings, start, mx.array(labels, dtype=mx.int32), features, mask


def loss_fn(model, example):
    import mlx.core as mx
    import mlx.nn as nn
    _, ids, embeds, start, labels, _, _ = example
    logits = model(ids, input_embeddings=embeds)[0, start:, :].astype(mx.float32)
    if logits.shape[0] != labels.shape[0]:
        raise RuntimeError("Сдвиг меток не соответствует logits")
    return nn.losses.cross_entropy(logits, labels, reduction="mean")


def check_forward(model, example):
    import mlx.core as mx
    _, ids, embeds, _, _, features, mask = example
    direct = model(ids, input_features=features, feature_attention_mask=mask)
    cached = model(ids, input_embeddings=embeds)
    error = float(mx.max(mx.abs(direct.astype(mx.float32) - cached.astype(mx.float32))).item())
    if not math.isfinite(error) or error > .02:
        raise RuntimeError("Предвычисленный энкодер изменяет исходные logits")
    return error


def usage(mx):
    # На macOS ru_maxrss — байты. Не складывать с peak MLX.
    return dict(mlx_peak_bytes=int(mx.get_peak_memory()),
                rss_peak_bytes=int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss))


def update_lora(model, optimizer, grad):
    """Оптимизатор получает дерево массивов, а не внешнюю обёртку Qwen."""
    from mlx.utils import tree_flatten

    trainable = model.trainable_parameters()
    params = dict(tree_flatten(trainable))
    grads = dict(tree_flatten(grad))
    if (not params or set(grads) != set(params)
            or any(k.rsplit(".", 1)[-1] not in {"lora_a", "lora_b"} for k in params)
            or any(grads[k].shape != params[k].shape for k in params)):
        raise RuntimeError("Градиенты не совпадают с параметрами LoRA")
    updated = optimizer.apply_gradients(grad, trainable)
    if set(dict(tree_flatten(updated))) != set(params):
        raise RuntimeError("Оптимизатор вернул неожиданное дерево LoRA")
    # MLX Audio Model делегирует update внутреннему nn.Module, но не
    # поддерживает __getitem__. Не вызываем optimizer.update(model, grad).
    model.update(updated)


def train(output):
    import mlx.core as mx
    import mlx.nn as nn
    import mlx.optimizers as optim
    from mlx.utils import tree_flatten

    started = time.monotonic()
    rows = read_json(output / "smoke.LOCAL.json")
    if len(rows) != 4:
        raise RuntimeError("Ожидалось четыре реальных train-клипа")
    model, versions = acquire_model()
    example = make_example(model, rows[0])
    forward_error = check_forward(model, example)
    base_loss = float(loss_fn(model, example).item())
    params = inject(model)
    zero_loss = float(loss_fn(model, example).item())
    if not math.isfinite(base_loss) or abs(base_loss - zero_loss) > .01:
        raise RuntimeError("Нулевой адаптер изменил базовую модель")
    initial_b = {k: v for k, v in params.items() if k.endswith(".lora_b")}
    optimizer = optim.Adam(learning_rate=3e-5)
    losses = []
    for i in range(STEPS):
        ex = example if i == 0 else make_example(model, rows[i])
        # Данные и фиксированные аудиопредставления — константы backward.
        grad_fn = nn.value_and_grad(model, lambda m: loss_fn(m, ex))
        loss, grad = grad_fn(model)
        value = float(loss.item())
        if not math.isfinite(value):
            raise RuntimeError("Не конечный loss")
        for _, g in tree_flatten(grad):
            if not bool(mx.all(mx.isfinite(g)).item()):
                raise RuntimeError("Не конечный градиент")
        update_lora(model, optimizer, grad)
        mx.eval(model.trainable_parameters(), optimizer.state)
        losses.append(value)
        print(f"LoRA smoke: {i+1}/{STEPS}, loss={value:.4f}, peak={mx.get_peak_memory()/1024**3:.2f} GiB", flush=True)
    final = dict(tree_flatten(model.trainable_parameters()))
    changed = sum(bool(mx.any(final[k] != v).item()) for k, v in initial_b.items())
    if changed == 0:
        raise RuntimeError("Оптимизатор не изменил ни одного LoRA B")
    model.eval()
    # Отключение на том же объекте обязано восстановить baseline; это
    # техническая проверка обратимости для будущих языковых адаптеров.
    set_adapter_enabled(model, False)
    disabled_loss = float(loss_fn(model, example).item())
    set_adapter_enabled(model, True)
    if not math.isfinite(disabled_loss) or abs(disabled_loss - base_loss) > .01:
        raise RuntimeError("Отключение LoRA не вернуло исходный loss")
    saved_loss = float(loss_fn(model, example).item())
    if not math.isfinite(saved_loss):
        raise RuntimeError("Не конечный loss после LoRA")
    dst = output / "adapters.safetensors"
    mx.save_safetensors(str(dst), final)
    write_json(output / "train-result.json", dict(revision=REVISION, versions=versions,
              adapter_format=ADAPTER_FORMAT, rank=RANK, last_layers=LAST_LAYERS,
              targets=list(TARGETS), scale=1., learning_rate=3e-5, steps=STEPS, losses=losses,
              base_loss=base_loss, zero_adapter_loss=zero_loss, disabled_adapter_loss=disabled_loss,
              saved_loss=saved_loss,
              forward_max_difference=forward_error, changed_lora_b=changed,
              tensors=len(final), trainable_parameters=sum(v.size for v in final.values()),
              adapter_sha256=sha(dst.read_bytes()), seconds=round(time.monotonic()-started, 3), **usage(mx)))


def reload_adapter(output):
    import mlx.core as mx
    from mlx.utils import tree_flatten

    meta = read_json(output / "train-result.json")
    dst = output / "adapters.safetensors"
    if (meta["revision"] != REVISION or meta.get("adapter_format") != ADAPTER_FORMAT
            or meta.get("rank") != RANK or meta.get("last_layers") != LAST_LAYERS
            or meta.get("targets") != list(TARGETS) or sha(dst.read_bytes()) != meta["adapter_sha256"]):
        raise RuntimeError("Адаптер не соответствует smoke")
    model, versions = acquire_model()
    params = inject(model)
    weights = mx.load(str(dst))
    if set(params) != set(weights) or any(weights[k].shape != params[k].shape for k in params):
        raise RuntimeError("Формат сохранённого адаптера не совпадает")
    model.load_weights(list(weights.items()), strict=False)
    model.eval()
    restored = dict(tree_flatten(model.trainable_parameters()))
    if not all(bool(mx.all(restored[k] == weights[k]).item()) for k in weights):
        raise RuntimeError("Не удалось точно загрузить сохранённые веса")
    rows = read_json(output / "smoke.LOCAL.json")
    ex = make_example(model, rows[0])
    restored_loss = float(loss_fn(model, ex).item())
    if not math.isfinite(restored_loss) or abs(restored_loss - meta["saved_loss"]) > .01:
        raise RuntimeError("Loss после перезагрузки не совпадает")
    # На другом train-клипе: это проверка совместимости generate, НЕ accuracy.
    from course_qwen_smoke import read_audio
    import numpy as np
    audio = np.pad(read_audio(Path(rows[-1]["audio"]), rows[-1]["sha256"]), (1600, 1600))
    started = time.monotonic()
    result = model.generate(audio, language=None, temperature=0., top_p=1., top_k=0, max_tokens=128, verbose=False)
    if not isinstance(result.text, str) or not result.text.strip():
        raise RuntimeError("Адаптер не совместим с нейтральным generate")
    write_json(output / "reload-result.json", dict(versions=versions, restored_loss=restored_loss,
              generate_nonempty=True, generate_seconds=round(time.monotonic()-started, 3), **usage(mx)))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--archive", type=Path, default=EN_ARCHIVE)
    p.add_argument("--cv6", type=Path, default=CV6_ROOT)
    p.add_argument("--audit", type=Path, default=AUDIT)
    p.add_argument("--output", type=Path)
    p.add_argument("--prepare-only", action="store_true")
    p.add_argument("--resume", action="store_true", help="Повторить обучение на ранее подготовленных WAV; нужен --output")
    p.add_argument("--phase", choices=("train", "reload"), help=argparse.SUPPRESS)
    a = p.parse_args()
    if a.resume and (not a.output or a.prepare_only or a.phase):
        p.error("--resume требует --output и несовместим с --prepare-only/--phase")
    output = resolve_report_path(a.output or new_report_path("stt-finetune", ""))
    if a.phase:
        if not output.is_dir() or not (output / "smoke.LOCAL.json").is_file():
            raise SystemExit("Нет подготовленного набора smoke")
        (train if a.phase == "train" else reload_adapter)(output)
        return
    # При неверном --resume не перезаписываем прежние отчёты.
    prepared = validate_prepared(output, a.cv6.expanduser()) if a.resume else None
    if not a.resume:
        output.mkdir(parents=True, exist_ok=False)
    print("Отчёты:", output, flush=True)
    report = {"revision": REVISION, "product_switch": False, "purpose": "engineering_smoke",
              "status": "incomplete"}
    try:
        if prepared is None:
            prepare(a.archive.expanduser(), a.cv6.expanduser(), a.audit.expanduser(), output)
            report["data"] = read_json(output / "data-summary.json")
        else:
            report["data"] = prepared
            report["reused_prepared"] = True
            print("Повторно использованы проверенные WAV:", prepared["prepared"], flush=True)
        if a.prepare_only:
            report["status"] = "prepared_only"
            return
        for phase in ("train", "reload"):
            report["phase"] = phase
            # Два независимых процесса, чтобы не держать две Qwen одновременно.
            subprocess.run([sys.executable, "-u", str(Path(__file__).resolve()),
                            "--phase", phase, "--output", str(output)], check=True)
            report[phase] = read_json(output / (phase + "-result.json"))
        report["status"] = "smoke_passed"
    except Exception as exc:
        report["status"] = "blocked"
        report["error_type"] = type(exc).__name__
        if (output / "data-summary.json").exists():
            report["data"] = read_json(output / "data-summary.json")
        raise
    finally:
        write_json(output / "share.json", report)
        print("Для передачи:", output / "share.json", flush=True)


if __name__ == "__main__":
    main()
