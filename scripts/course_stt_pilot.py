"""Локальный пилот на двух официальных train и повторная парная оценка."""
import argparse
from collections import defaultdict
import hashlib
import math
from pathlib import Path
import random
import re
import time
import unicodedata

import course_stt_finetune as ft
import course_stt_signal_context as audit
from course_stt_quality import atomic, get, production_pcm, score, summarize, tokens
from course_qwen_smoke import read_audio
from report_paths import REPORTS, resolve_report_path

RU = Path.home() / "ai-tutor-validation/stt-training/ru/fleurs-ru-train.parquet"
RU_HASH = "03f0fdb6a03afc9335571334d783a3e7f95412d7731bb0946b681e816a1e1069"
RU_REV = "8d6448449ef85cacf10301f85c215be519e08061"
OUT = REPORTS / "stt-pilot-ru-en-v1"
PAIRS = 128
LR = 1e-5


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def clean_ru(text):
    text = unicodedata.normalize("NFC", " ".join((text or "").split()))
    if (len(text) <= 180 and re.search("[а-яёА-ЯЁ]", text)
            and re.fullmatch(r"""[а-яёА-ЯЁ0-9 ,.!?:;«»"()'—–…-]+""", text)):
        return text
    return ""


def russian_rows(path, out, blocked, excluded_text):
    import pyarrow.parquet as pq
    import numpy as np
    # id в FLEURS обозначает предложение, а не диктора.
    accepted, ids, seen = [], set(), set(excluded_text)
    source = pq.ParquetFile(path)
    for batch in source.iter_batches(batch_size=16, columns=["id", "audio", "raw_transcription"]):
        for r in batch.to_pylist():
            text = clean_ru(r["raw_transcription"])
            key = tuple(tokens(text))
            if not key or key in seen or r["id"] in ids:
                continue
            payload = r["audio"]["bytes"]
            if not payload:
                raise ValueError("В FLEURS нет встроенного звука")
            pcm = ft.encode_pcm(payload)
            seconds = len(pcm) / (2 * ft.RATE)
            h = ft.sha(pcm)
            if not .25 <= seconds <= ft.MAX_SECONDS or h in blocked or len(pcm) % 2:
                continue
            if np.ptp(np.frombuffer(pcm, dtype="<i2").astype(np.int32)) < 100:
                continue
            uid = "fleurs-ru-" + h[:24]
            wav = out / "audio" / (uid + ".wav")
            ft.pcm_wave(wav, pcm)
            accepted.append(dict(id=uid, sha256=h, audio=str(wav), text=text, seconds=seconds,
                                 split="train", language="ru", source="google/fleurs",
                                 revision=RU_REV, license="CC-BY-4.0", sentence_id=r["id"]))
            ids.add(r["id"])
            seen.add(key)
            blocked.add(h)
            if len(accepted) == PAIRS:
                return accepted
    return accepted


def balanced(en, ru):
    n = min(len(en), len(ru), PAIRS)
    if n < 16:
        raise ValueError(f"Недостаточно данных для пилота EN={len(en)}, RU={len(ru)}")
    rng = random.Random(42)
    result = []
    for a, b in zip(rng.sample(en, n), rng.sample(ru, n)):
        result.extend((a, b) if rng.getrandbits(1) else (b, a))
    if len({r["sha256"] for r in result}) != len(result):
        raise ValueError("Повтор PCM в обучении")
    return result


def prepare(out, ru, en, records, blocked):
    work = out / "data"
    work.mkdir(parents=True, exist_ok=True)
    if not (work / "train.LOCAL.json").exists():
        # После прерывания подготовки перезаписываем только собственные WAV.
        if (work / "audio").exists():
            import tempfile
            work = Path(tempfile.mkdtemp(dir=out, prefix="data-retry-"))
        ft.prepare(en, ft.CV6_ROOT, ft.AUDIT, work, limit=PAIRS * 2, speaker_cap=8)
    english = get(work / "train.LOCAL.json")
    excluded = {tuple(tokens(r["reference"])) for r in records if r["reference"]}
    english = [r for r in english if r["sha256"] not in blocked and r["split"] == "train"
               and r["language"] == "en" and r["source"] == "common_voice_spontaneous_6.0"]
    blocked.update(r["sha256"] for r in english)
    print("Отбор русской речи FLEURS", flush=True)
    russian = russian_rows(ru, work, blocked, excluded)
    return balanced(english, russian)


def train(model, rows, out):
    import mlx.core as mx
    import mlx.nn as nn
    import mlx.optimizers as optim
    from mlx.utils import tree_flatten
    started = time.monotonic()
    optimizer = optim.Adam(learning_rate=LR)
    probe = ft.make_example(model, rows[0])
    ft.set_adapter_enabled(model, False)
    base = float(ft.loss_fn(model, probe).item())
    ft.set_adapter_enabled(model, True)
    zero = float(ft.loss_fn(model, probe).item())
    if not math.isfinite(base + zero) or abs(base - zero) > .01:
        raise RuntimeError("Нулевой адаптер изменил исходный loss")
    losses = []
    for i, row in enumerate(rows, 1):
        ex = ft.make_example(model, row)
        grad_fn = nn.value_and_grad(model, lambda m: ft.loss_fn(m, ex))
        loss, grad = grad_fn(model)
        value = float(loss.item())
        if not math.isfinite(value) or not all(bool(mx.all(mx.isfinite(g)).item())
                                               for _, g in tree_flatten(grad)):
            raise RuntimeError(f"Неконечное значение на шаге {i}")
        ft.update_lora(model, optimizer, grad)
        mx.eval(model.trainable_parameters(), optimizer.state)
        losses.append(value)
        if i % 16 == 0 or i == len(rows):
            print(f"Обучение {i}/{len(rows)}, средний loss последних шагов {sum(losses[-16:])/len(losses[-16:]):.4f}", flush=True)
    params = dict(tree_flatten(model.trainable_parameters()))
    if not all(bool(mx.all(mx.isfinite(v)).item()) for v in params.values()):
        raise RuntimeError("Неконечные веса адаптера")
    changed = sum(bool(mx.any(v != 0).item()) for k, v in params.items() if k.endswith(".lora_b"))
    if not changed:
        raise RuntimeError("LoRA не обновилась")
    ft.set_adapter_enabled(model, False)
    disabled = float(ft.loss_fn(model, probe).item())
    ft.set_adapter_enabled(model, True)
    if not math.isfinite(disabled) or abs(disabled - base) > .01:
        raise RuntimeError("Отключение LoRA не восстановило базовый loss")
    path = out / "adapters.safetensors"
    mx.save_safetensors(str(path), params)
    info = dict(steps=len(rows), learning_rate=LR, rank=ft.RANK, last_layers=ft.LAST_LAYERS,
                targets=list(ft.TARGETS), adapter_format=ft.ADAPTER_FORMAT, adapter_sha256=digest(path),
                seconds=round(time.monotonic()-started, 2), changed_lora_b=changed,
                base_loss=base, disabled_loss=disabled, **ft.usage(mx))
    atomic(out / "train.json", info)
    return info


def metrics(cases):
    groups = defaultdict(list)
    for c in cases:
        b = c["scores"]["baseline"]
        labels = ["all", b["slice"]]
        if b["exact_n"] and b["seconds"] <= 3.5:
            labels.append("short_verbatim")
        if b["negative"]:
            labels.append("intentional_wrong")
        for label in set(labels):
            groups[b["subset"], label].append(c)
    result = defaultdict(dict)
    for (subset, label), rows in groups.items():
        result[subset][label] = dict(
            baseline=summarize([r["scores"]["baseline"] for r in rows]),
            adapter=summarize([r["scores"]["adapter"] for r in rows]),
            paired=audit.paired(rows, "adapter"))
    return dict(result)


def compare(model, records, previous, out, fingerprint):
    import numpy as np
    decode, _, _ = audit.load_decoder(model)
    cases, mismatches = [], []
    for i, r in enumerate(records):
        path = out / "scores" / (r["id"] + ".json")
        if path.exists():
            c = get(path)
            if c["fingerprint"] != fingerprint or c["id"] != r["id"]:
                raise ValueError("Устаревшая запись сравнения")
        else:
            pcm, flat = production_pcm(read_audio(Path(r["path"]), r["sha256"]))
            padded = np.pad(pcm, (1600, 1600))
            c = dict(id=r["id"], fingerprint=fingerprint, scores={})
            for arm in (("adapter", "baseline") if i % 2 else ("baseline", "adapter")):
                ft.set_adapter_enabled(model, arm == "adapter")
                row = (dict(text="", output="", language=None, error=None, changes=0, retry=0, ms=0.)
                       if flat else decode(padded, False))
                if row["error"]:
                    raise RuntimeError(f"Ошибка ASR {arm} {r['id']} {row['error']}")
                c["scores"][arm] = dict(score({**r, "seconds": round(len(pcm)/ft.RATE, 5)},
                                              dict(row, gain=1., pad=0 if flat else 1600)), flat=flat)
            atomic(path, c)
        before = previous[r["id"]]["scores"]["baseline"]
        if any(before[k] != c["scores"]["baseline"][k] for k in audit.PARITY):
            mismatches.append(r["id"])
        cases.append(c)
        if len(cases) % 20 == 0 or len(cases) == len(records):
            print(f"Парное сравнение {len(cases)}/{len(records)}", flush=True)
    return cases, mismatches


def run(args, out, report):
    import numpy as np
    print("Проверка источников и контрольных записей", flush=True)
    if digest(args.ru) != RU_HASH:
        raise ValueError("SHA-256 FLEURS RU не совпадает с опубликованным train ревизии 8d64484")
    manifest, previous = audit.frozen(ft.AUDIT.parent)
    records = manifest["records"]
    blocked = {r["sha256"] for r in get(ft.CV6_ROOT / "references.json") + records}
    for ref in records:
        x = read_audio(Path(ref["path"]), ref["sha256"])
        blocked.add(ft.sha(np.clip(np.rint(x * 32768), -32768, 32767).astype("<i2").tobytes()))
    en_sha = get(ft.CV6_ROOT / "sources.json")["en"]["sha256"]
    state = dict(ru=RU_HASH, en=en_sha, revision=ft.REVISION, versions=ft.VERSIONS,
                 manifest=digest(ft.AUDIT), prior=digest(ft.AUDIT.parent / "share.json"),
                 code={p.name: digest(p) for p in (Path(__file__), Path(ft.__file__), Path(audit.__file__),
                       Path(__file__).with_name("course_stt_quality.py"), Path(__file__).with_name("course_qwen_runtime.py"),
                       Path(__file__).with_name("qwen_language_mask.py"), Path(__file__).with_name("course_qwen_mask_audit.py"),
                       Path(__file__).with_name("course_qwen_smoke.py"))})
    marker = out / "sources.json"
    if marker.exists() and get(marker) != state:
        raise ValueError("Изменены данные или код, задай новый --output reports/stt-pilot-ru-en-v2")
    atomic(marker, state)
    panel = out / "panel.LOCAL.json"
    if not panel.exists():
        rows = prepare(out, args.ru, args.en, records, blocked.copy())
        atomic(panel, rows)
    rows = get(panel)
    if (not 32 <= len(rows) <= PAIRS*2 or len({r["sha256"] for r in rows}) != len(rows)
            or sum(r["language"] == "en" for r in rows)*2 != len(rows)):
        raise ValueError("Нарушен баланс или обнаружен дубликат")
    for r in rows:
        if (r["split"] != "train" or r["sha256"] in blocked or
                (r["source"], r["language"]) not in {("google/fleurs", "ru"), ("common_voice_spontaneous_6.0", "en")}):
            raise ValueError("Нарушены границы train")
        read_audio(Path(r["audio"]), r["sha256"])
    report["data"] = {lang: dict(n=len(part), seconds=round(sum(r["seconds"] for r in part), 2),
                                  short=sum(r["seconds"] <= 3.5 for r in part),
                                  one_word=sum(len(tokens(r["text"])) == 1 for r in part))
                      for lang in ("ru", "en") for part in [[r for r in rows if r["language"] == lang]]}
    report["data"]["en_groups"] = len({r["group"] for r in rows if r["language"] == "en"})
    print("Обучающая выборка", report["data"], flush=True)
    run_id = ft.sha((digest(marker) + digest(panel)).encode())
    identity = out / "identity.json"
    if identity.exists() and get(identity)["id"] != run_id:
        raise ValueError("Изменена обучающая панель")
    atomic(identity, dict(id=run_id))
    report["phase"] = "train"
    model, _ = ft.acquire_model()
    params = ft.inject(model)
    if not (out / "train.json").exists():
        train(model, rows, out)
    meta = get(out / "train.json")
    dst = out / "adapters.safetensors"
    if digest(dst) != meta["adapter_sha256"]:
        raise ValueError("Повреждён адаптер пилота")
    import mlx.core as mx
    weights = mx.load(str(dst))
    if set(params) != set(weights) or any(weights[k].shape != params[k].shape for k in params):
        raise ValueError("Не совпадают параметры LoRA")
    model.load_weights(list(weights.items()), strict=False)
    model.eval()
    from mlx.utils import tree_flatten
    actual = dict(tree_flatten(model.trainable_parameters()))
    if not all(bool(mx.all(actual[k] == v).item()) for k, v in weights.items()):
        raise RuntimeError("Веса после загрузки не совпали")
    report.update(train=meta, phase="compare")
    cases, mismatch = compare(model, records, previous, out, run_id + meta["adapter_sha256"])
    report.update(metrics=metrics(cases), baseline_mismatches=mismatch, memory=ft.usage(mx),
                  status="baseline_mismatch" if mismatch else "compared", phase="complete",
                  per_record=[dict(id=c["id"], scores=c["scores"]) for c in cases])
    for subset, groups in report["metrics"].items():
        g = groups["short_verbatim"]
        print(subset, "короткие, точные ответы", g["baseline"]["exact"], "→",
              g["adapter"]["exact"], "из", g["baseline"]["exact_n"], flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ru", type=Path, default=RU)
    parser.add_argument("--en", type=Path, default=ft.EN_ARCHIVE)
    parser.add_argument("--output", type=Path, default=OUT)
    args = parser.parse_args()
    out = resolve_report_path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()) and not (out / "pilot.lock").exists():
        raise ValueError("Для пилота нужен отдельный каталог отчёта")
    import fcntl
    with (out / "pilot.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        report = dict(purpose="bilingual_pilot_v1", product_switch=False, revision=ft.REVISION,
                      phase="prepare", status="incomplete")
        try:
            run(args, out, report)
        except Exception as exc:
            report.update(status="blocked", error_type=type(exc).__name__)
            atomic(out / "failure.json", report)
            print("Ошибка на этапе", report["phase"], out / "failure.json", flush=True)
            raise
        atomic(out / "share.json", report)
        print("Для передачи", out / "share.json", flush=True)


if __name__ == "__main__":
    main()
