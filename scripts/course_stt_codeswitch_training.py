"""Изолированное исследование адаптации Qwen на смешанной речи RU/EN."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import random
import re
import time
import unicodedata

import course_stt_finetune as ft
import course_stt_pilot as pilot
import course_stt_signal_context as audit
from course_qwen_smoke import read_audio
from course_qwen_runtime import supported_course_script
from course_stt_codeswitch import PLAN, OUT as SYNTHETIC, read_wav, score as cs_score
from course_stt_quality import atomic, get, production_pcm, score, scripts, tokens
from course_stt_whisper_codeswitch import panel as synthetic_panel
from report_paths import REPORTS, resolve_report_path

REPO = "byan/cs-fleurs"
REV = "0cdbf166c5517ae4b6eb1c54248522eedec53017"
LICENSE = "CC-BY-NC-4.0"
OUT = REPORTS / "stt-codeswitch-adapter-v1"
MONO = REPORTS / "stt-pilot-ru-en-v1/panel.LOCAL.json"
COUNTS = {"train": 512, "dev": 64, "test": 128}
MINIMUM = {"train": 300, "dev": 40, "test": 80}
MAX_DURATION = 12
EPOCHS = 2
LR = 3e-5
SEED = "cs-ru-en-lora-20261220-v1"
SOURCES = {"train": "xtts/train", "test": "read/test"}


def order(value):
    return hashlib.sha256((SEED + str(value)).encode()).hexdigest()


def clean(text):
    if not isinstance(text, str):
        return ""
    text = unicodedata.normalize("NFC", " ".join(re.sub(r"\*\*([^*]+)\*\*", r"\1", text).split()))
    if (len(text) <= 180 and scripts(text) == {"LATIN", "CYRILLIC"} and supported_course_script(text)
            and not any(x in text for x in ("<", ">", "*", "[", "]", "\x00"))):
        return text
    return ""


def group_id(value):
    m = re.match(r"^(\d+)(?:_|$)", str(value))
    if not m:
        raise ValueError("Неизвестный формат идентификатора исходного предложения CS-FLEURS")
    return str(int(m[1]))


def audio_path(raw, root):
    name = raw.get("file_name") or raw.get("audio")
    if isinstance(name, dict):
        name = name.get("path")
    if not isinstance(name, str) or not name:
        return None
    p = PurePosixPath(name)
    if p.is_absolute() or ".." in p.parts or p.suffix.lower() not in (".wav", ".flac", ".mp3"):
        raise ValueError("Некорректный путь аудио в метаданных")
    return str(p if str(p).startswith(root + "/") else PurePosixPath(root) / p)


def metadata(path, root):
    rows = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            r = json.loads(line)
            if r.get("language") != "rus-eng":
                continue
            uid = str(r["id"])
            text = clean(r["text"])
            duration = float(r["duration"])
            rows.append(dict(source_id=uid, group=group_id(uid), text=text,
                             duration=duration, speaker=str(r["speaker"]), remote=audio_path(r, root)))
    if not rows:
        raise ValueError("В закреплённых метаданных нет rus-eng")
    return rows


def select(rows, count, groups, texts, split):
    """Детерминированный отбор по предложениям; баланс по дикторам.
    Не выбираем записи по успеху существующей модели."""
    by_speaker = defaultdict(list)
    for r in sorted(rows, key=lambda x: order(x["source_id"])):
        if r["text"] and math.isfinite(r["duration"]) and .5 <= r["duration"] <= MAX_DURATION:
            by_speaker[r["speaker"]].append(r)
    accepted = []
    while by_speaker and len(accepted) < count:
        for speaker in sorted(list(by_speaker), key=order):
            remaining = by_speaker[speaker]
            while remaining:
                r = remaining.pop()
                key = tuple(tokens(r["text"]))
                if r["group"] in groups or key in texts:
                    continue
                groups.add(r["group"])
                texts.add(key)
                accepted.append({**r, "split": split})
                break
            if not remaining:
                del by_speaker[speaker]
            if len(accepted) == count:
                break
    if len(accepted) < MINIMUM[split]:
        raise ValueError(f"Недостаточно независимых примеров {split}: {len(accepted)}")
    return accepted


def download(name):
    from huggingface_hub import hf_hub_download
    return Path(hf_hub_download(REPO, name, repo_type="dataset", revision=REV, token=False))


def prepare(out, mono, old, syn, synthetic):
    import numpy as np
    marker = out / "panel.LOCAL.json"
    excluded = {tuple(tokens(r["reference"])) for r in old if r["reference"]}
    excluded.update(tuple(tokens(ref)) for _, _, ref, _ in PLAN if ref)
    blocked = {r["sha256"] for r in old}
    def pcm_hash(x):
        return ft.sha(np.clip(np.rint(x * 32768), -32768, 32767).astype("<i2").tobytes())
    for r in old:
        blocked.add(pcm_hash(read_audio(Path(r["path"]), r["sha256"])))
    for r in syn:
        blocked.add(pcm_hash(read_wav(synthetic/"audio"/(r["id"]+".wav"), r["wav_sha256"])))
    if marker.exists():
        rows = get(marker)
        if not (out / "panel.sha256").exists() or (out / "panel.sha256").read_text().strip() != pilot.digest(marker):
            raise ValueError("Изменён или не полностью записан panel.LOCAL.json")
    else:
        print("Метаданные CS-FLEURS: только rus-eng, без загрузки остальных языков", flush=True)
        meta = {k: metadata(download(v + "/metadata.jsonl"), v) for k, v in SOURCES.items()}
        # Отбор read/test фиксируем раньше train/dev. Исключаем ВСЕ его
        # исходные предложения, включая не попавшие в выбранный тест.
        test_groups = {r["group"] for r in meta["test"]}
        test_texts = {tuple(tokens(r["text"])) for r in meta["test"] if r["text"]}
        test = select(meta["test"], COUNTS["test"], set(), set(excluded), "test")
        groups, texts = set(test_groups), excluded | test_texts
        dev = select(meta["train"], COUNTS["dev"], groups, texts, "dev")
        train = select(meta["train"], COUNTS["train"], groups, texts, "train")
        chosen = train + dev + test
        # Некоторые версии AudioFolder содержат только ID: в таком случае
        # разрешаем путь по точному имени файла, не скачивая аудио дерева.
        if any(not r["remote"] for r in chosen):
            from huggingface_hub import HfApi
            files = HfApi().list_repo_files(REPO, repo_type="dataset", revision=REV, token=False)
            names = defaultdict(list)
            for name in files:
                p = PurePosixPath(name)
                if p.suffix.lower() in (".wav", ".flac", ".mp3"):
                    names[p.stem].append(name)
            for r in chosen:
                if not r["remote"]:
                    root = SOURCES["test" if r["split"] == "test" else "train"]
                    options = [n for n in names[r["source_id"]] if n.startswith(root + "/")]
                    if len(options) != 1:
                        raise ValueError("Не удалось однозначно определить файл " + r["source_id"])
                    r["remote"] = options[0]
        atomic(out / "selection.LOCAL.json", chosen)
        audio = out / "audio"
        audio.mkdir(exist_ok=True)

        def materialize(r):
            pcm = ft.encode_pcm(download(r["remote"]).read_bytes(), MAX_DURATION)
            seconds = len(pcm) / (2 * ft.RATE)
            if not .25 <= seconds <= MAX_DURATION + .05 or len(pcm) % 2:
                raise ValueError("Длительность WAV не соответствует границам: " + r["source_id"])
            if abs(seconds - r["duration"]) > .75:
                raise ValueError("Метаданные длительности не совпадают с аудио: " + r["source_id"])
            h = ft.sha(pcm)
            path = audio / (order(r["split"] + r["source_id"])[:24] + ".wav")
            ft.pcm_wave(path, pcm)
            return dict(r, id="cs-" + path.stem, audio=str(path), sha256=h,
                        seconds=seconds, language="mixed", matrix_language="ru",
                        source=REPO, revision=REV, license=LICENSE)

        with ThreadPoolExecutor(max_workers=4) as pool:
            rows = []
            for i, row in enumerate(pool.map(materialize, chosen), 1):
                rows.append(row)
                if i % 25 == 0 or i == len(chosen):
                    print(f"Подготовлено mixed {i}/{len(chosen)}", flush=True)
        # Защитный replay только из уже проверенного прежнего train.
        # FLEURS RU: исключаем совпадающие исходные предложения.
        en, ru = [], []
        for r in get(mono):
            if (r["split"] != "train" or r["sha256"] in blocked
                    or tuple(tokens(r["text"])) in texts):
                continue
            if (r["source"], r["language"]) == ("common_voice_spontaneous_6.0", "en"):
                en.append(r)
            elif (r["source"], r["language"]) == ("google/fleurs", "ru"):
                if str(r["sentence_id"]) not in test_groups:
                    ru.append(r)
        rows.extend(pilot.balanced(en, ru))
        atomic(marker, rows)
        (out / "panel.sha256").write_text(pilot.digest(marker)+"\n")
    # Повторный запуск проверяет и состав, и байты, не доверяет наличию WAV.
    seen, groups, texts = set(blocked), set(), set(excluded)
    for r in rows:
        if r["sha256"] in seen or tuple(tokens(r["text"])) in texts:
            raise ValueError("Пересечение с проверкой или дубликат текста/PCM")
        seen.add(r["sha256"])
        texts.add(tuple(tokens(r["text"])))
        read_audio(Path(r["audio"]), r["sha256"])
        if r["language"] == "mixed":
            if r["group"] in groups or r["revision"] != REV or r["license"] != LICENSE:
                raise ValueError("Пересечение групп или изменена ревизия")
            groups.add(r["group"])
        elif r["split"] != "train" or (r["source"], r["language"]) not in {
                ("google/fleurs", "ru"), ("common_voice_spontaneous_6.0", "en")}:
            raise ValueError("Некорректный моноязычный replay")
    for split, minimum in MINIMUM.items():
        if sum(r["split"] == split and r["language"] == "mixed" for r in rows) < minimum:
            raise ValueError("Неполная панель " + split)
    return rows


def mixed_metrics(cases):
    def one(rows):
        total = lambda k: sum(r[k] for r in rows)
        rate = lambda a, b: round(100 * total(a) / total(b), 2) if total(b) else None
        return dict(n=len(rows), exact=total("exact"), en_exact=total("en_exact"),
                    words=total("words"), edits=total("edits"), wer=rate("edits", "words"),
                    en_words=total("en_words"), en_edits=total("en_edits"), en_wer=rate("en_edits", "en_words"),
                    ru_words=total("ru_words"), ru_edits=total("ru_edits"), ru_wer=rate("ru_edits", "ru_words"),
                    correction=total("correction"), noise_output=total("noise_output"), empty=total("empty"),
                    p95_ms=sorted(r["ms"] for r in rows)[max(0, math.ceil(len(rows)*.95)-1)] if rows else None)
    a, b = [one([r[arm] for r in cases]) for arm in ("baseline", "adapter")]
    return dict(baseline=a, adapter=b,
                exact_gains=sum(not r["baseline"]["exact"] and r["adapter"]["exact"] for r in cases),
                exact_losses=sum(r["baseline"]["exact"] and not r["adapter"]["exact"] for r in cases),
                new_corrections=sum(not r["baseline"]["correction"] and r["adapter"]["correction"] for r in cases),
                new_noise=sum(not r["baseline"]["noise_output"] and r["adapter"]["noise_output"] for r in cases),
                new_empty=sum(not r["baseline"]["empty"] and r["adapter"]["empty"] for r in cases))


def improved(m):
    a, b = m["baseline"], m["adapter"]
    return (b["edits"] < a["edits"] and b["en_edits"] < a["en_edits"]
            and b["ru_edits"] <= a["ru_edits"] and b["exact"] >= a["exact"]
            and not any(m[k] for k in ("new_corrections", "new_noise", "new_empty")))


def protect(cases, records):
    a, b = ([c["scores"][arm] for c in cases] for arm in ("baseline", "adapter"))
    # Проверяем каждую контрольную группу отдельно. Нельзя компенсировать
    # ухудшение короткого английского улучшением длинного русского.
    refs = {r["id"]: scripts(r["reference"]) for r in records}
    paired = audit.paired(cases, "adapter")
    ok = not any(paired[k] for k in (*audit.REGRESSIONS.values(), "lost_mixed"))
    ok &= sum(x["proxy_edits"] for x in b) <= sum(x["proxy_edits"] for x in a)
    for label in ("en", "ru", "short", "all"):
        pairs = [(x,y) for x,y in zip(a,b) if x["exact_n"] and
                 (label == "all" or label == "short" and x["seconds"] <= 3.5
                  or label in ("en", "ru") and refs[x["id"]] == ({"LATIN"} if label == "en" else {"CYRILLIC"}))]
        if pairs:
            ok &= (sum(y["edits"] for x,y in pairs) <= sum(x["edits"] for x,y in pairs)
                   and sum(y["exact"] for x,y in pairs) >= sum(x["exact"] for x,y in pairs))
    ok &= sum(x["positive_accept"] for x in b) >= sum(x["positive_accept"] for x in a)
    return bool(ok)


def pair(model, decode, pcm, ref, corrected=None):
    import numpy as np
    pcm, flat = production_pcm(pcm)
    result = {}
    for arm in ("baseline", "adapter"):
        ft.set_adapter_enabled(model, arm == "adapter")
        row = dict(text="", output="", error=None, retry=0, ms=0.) if flat else decode(np.pad(pcm, (1600, 1600)), False)
        if row["error"]:
            raise RuntimeError("Ошибка ASR " + str(row["error"]))
        result[arm] = cs_score(ref, corrected, row)
    return result


def compare_mixed(model, decode, rows, label):
    result = []
    for i, r in enumerate(rows, 1):
        pcm = read_audio(Path(r["audio"]), r["sha256"])
        result.append(pair(model, decode, pcm, r["text"]))
        if i % 20 == 0 or i == len(rows):
            print(f"{label} {i}/{len(rows)}", flush=True)
    return mixed_metrics(result)


def train_epoch(model, rows, epoch, out):
    import mlx.core as mx
    import mlx.nn as nn
    import mlx.optimizers as optim
    from mlx.utils import tree_flatten
    rng = random.Random(4200 + epoch)
    mixed = [r for r in rows if r["language"] == "mixed"]
    mono = [r for r in rows if r["language"] != "mixed"]
    rng.shuffle(mixed)
    rng.shuffle(mono)
    # Регулярный моноязычный replay, а не отдельный блок, который модель забудет.
    order_rows = []
    n_mono = len(mono)
    for i, r in enumerate(mixed):
        order_rows.append(r)
        next_count = (i+1) * n_mono // len(mixed)
        while n_mono - len(mono) < next_count:
            order_rows.append(mono.pop())
    opt = optim.Adam(learning_rate=LR)
    ft.set_adapter_enabled(model, True)
    losses = []
    for i, r in enumerate(order_rows, 1):
        ex = ft.make_example(model, r)
        loss, grad = nn.value_and_grad(model, lambda m: ft.loss_fn(m, ex))(model)
        val = float(loss.item())
        if not math.isfinite(val) or not all(bool(mx.all(mx.isfinite(g)).item()) for _, g in tree_flatten(grad)):
            raise RuntimeError(f"Неконечный gradient/loss на шаге {i}")
        ft.update_lora(model, opt, grad)
        mx.eval(model.trainable_parameters(), opt.state)
        losses.append(val)
        if i % 25 == 0 or i == len(order_rows):
            print(f"Эпоха {epoch}/{EPOCHS}: {i}/{len(order_rows)} loss={sum(losses[-25:])/len(losses[-25:]):.4f}", flush=True)
    params = dict(tree_flatten(model.trainable_parameters()))
    if not all(bool(mx.all(mx.isfinite(v)).item()) for v in params.values()):
        raise RuntimeError("Неконечные веса адаптера")
    if not any(bool(mx.any(v != 0).item()) for k,v in params.items() if k.endswith(".lora_b")):
        raise RuntimeError("Адаптер не обновился")
    path = out / f"epoch-{epoch}.safetensors"
    tmp = out / f"epoch-{epoch}.tmp.safetensors"
    mx.save_safetensors(str(tmp), params)
    tmp.replace(path)
    return dict(steps=len(losses), mean_loss=sum(losses)/len(losses), sha256=pilot.digest(path), **ft.usage(mx))


def restore(model, path, sha, strength=1.):
    import mlx.core as mx
    from mlx.utils import tree_flatten
    if pilot.digest(path) != sha:
        raise ValueError("Нарушена целостность checkpoint")
    params = dict(tree_flatten(model.trainable_parameters()))
    weights = mx.load(str(path))
    if set(params) != set(weights) or any(weights[k].shape != params[k].shape for k in params):
        raise ValueError("Не совпадают параметры LoRA")
    weights = {k:v*strength if k.endswith(".lora_b") else v for k,v in weights.items()}
    model.load_weights(list(weights.items()), strict=False)
    mx.eval(model.trainable_parameters())
    if not all(bool(mx.all(dict(tree_flatten(model.trainable_parameters()))[k] == v).item()) for k,v in weights.items()):
        raise RuntimeError("Не удалось восстановить веса")
    ft.set_adapter_enabled(model, True)


def run(args, out, report):
    manifest, previous = audit.frozen(ft.AUDIT.parent)
    old = manifest["records"]
    syn, identity, _ = synthetic_panel(args.synthetic)
    fingerprint = dict(dataset=REPO, revision=REV, license=LICENSE, model=ft.REVISION,
                       mono=pilot.digest(args.mono_panel), old=pilot.digest(ft.AUDIT),
                       old_scores=pilot.digest(ft.AUDIT.parent/"share.json"), synthetic=identity,
                       code={p.name:pilot.digest(p) for p in (Path(__file__),Path(ft.__file__),
                             Path(pilot.__file__),Path(audit.__file__))},
                       epochs=EPOCHS, lr=LR, counts=COUNTS, max_duration=MAX_DURATION)
    marker = out / "fingerprint.json"
    if marker.exists() and get(marker) != fingerprint:
        raise ValueError("Изменились входы/код: задайте новый --output")
    atomic(marker, fingerprint)
    report["phase"] = "prepare"
    rows = prepare(out, args.mono_panel, old, syn, args.synthetic)
    report["data"] = dict(Counter(r["split"] + ":" + r["language"] for r in rows))
    report["panel_sha256"] = pilot.digest(out/"panel.LOCAL.json")
    report["data_seconds"] = {split:round(sum(r["seconds"] for r in rows if r["split"]==split),2) for split in MINIMUM}
    report["dataset"] = dict(repo=REPO, revision=REV, license=LICENSE, independent_human="read/test; read speech, not spontaneous")
    print("Состав", report["data"], flush=True)
    if args.phase == "prepare":
        report["status"] = "prepared"
        return
    checkpoint_identity = out / "checkpoint-panel.json"
    if checkpoint_identity.exists() and get(checkpoint_identity)["sha256"] != report["panel_sha256"]:
        raise ValueError("Изменены данные обучения checkpoint")
    atomic(checkpoint_identity, dict(sha256=report["panel_sha256"]))
    train = [r for r in rows if r["split"] == "train"]
    dev = [r for r in rows if r["split"] == "dev"]
    test = [r for r in rows if r["split"] == "test"]
    report["phase"] = "train"
    model, _ = ft.acquire_model()
    ft.inject(model)
    probe = ft.make_example(model, train[0])
    ft.set_adapter_enabled(model, False)
    base = float(ft.loss_fn(model, probe).item())
    ft.set_adapter_enabled(model, True)
    if not math.isfinite(base) or abs(float(ft.loss_fn(model, probe).item())-base) > .01:
        raise RuntimeError("Нулевой адаптер изменяет baseline")
    report["forward_max_error"] = ft.check_forward(model, probe)
    decode, _, _ = audit.load_decoder(model)
    calib = [r for r in old if r["subset"] == "calibration"]
    options = []
    for epoch in range(1, EPOCHS+1):
        journal = out / f"epoch-{epoch}.json"
        path = out / f"epoch-{epoch}.safetensors"
        if journal.exists():
            meta = get(journal)
            restore(model, path, meta["sha256"])
        else:
            meta = train_epoch(model, train, epoch, out)
            atomic(journal, meta)
        for strength in (.5, 1.):
            restore(model, path, meta["sha256"], strength)
            key = f"dev-{epoch}-{strength}"
            j = out / (key+".json")
            if j.exists():
                result = get(j)
            else:
                m = compare_mixed(model, decode, dev, key)
                control, mismatch = pilot.compare(model, calib, previous, out/key, meta["sha256"]+key)
                result = dict(epoch=epoch, strength=strength, mixed=m, controls=pilot.metrics(control),
                              parity=mismatch, feasible=improved(m) and not mismatch and protect(control, calib))
                atomic(j, result)
            options.append(result)
            report["dev"] = options
            atomic(out/"share.json", report)
        restore(model, path, meta["sha256"])
    report["dev"] = options
    good = [r for r in options if r["feasible"]]
    # Если ни один вариант не безопасен, всё равно измеряем один наиболее
    # перспективный dev-checkpoint, но он не может быть принят.
    best = min(good or options, key=lambda r:(r["mixed"]["adapter"]["en_edits"],
                                             r["mixed"]["adapter"]["edits"], -r["mixed"]["adapter"]["exact"]))
    epoch, strength = best["epoch"], best["strength"]
    meta = get(out / f"epoch-{epoch}.json")
    restore(model, out / f"epoch-{epoch}.safetensors", meta["sha256"], strength)
    report["selected"] = dict(epoch=epoch, strength=strength, dev_feasible=best["feasible"], sha256=meta["sha256"])
    ft.set_adapter_enabled(model, False)
    if abs(float(ft.loss_fn(model, probe).item())-base) > .01:
        raise RuntimeError("Базовый loss изменился после обучения")
    report["phase"] = "sealed_test"
    report["human_mixed"] = compare_mixed(model, decode, test, "Новый человеческий test")
    regression, mismatch = pilot.compare(model, old, previous, out/"regression", meta["sha256"]+str(strength))
    report["regression"] = pilot.metrics(regression)
    report["baseline_mismatches"] = mismatch
    synthetic = defaultdict(list)
    for r in syn:
        pcm = read_wav(args.synthetic/"audio"/(r["id"]+".wav"), r["wav_sha256"])
        p = pair(model, decode, pcm, r["script"], r["unwanted_correction"])
        synthetic[r["group"]].append(p)
        if r["group"] not in ("en", "ru", "noise"):
            synthetic["mixed"].append(p)
    report["synthetic"] = {k:mixed_metrics(v) for k,v in synthetic.items()}
    # Обязательны оба независимых сигнала качества и невредительство.
    report["screen_pass"] = bool(best["feasible"] and not mismatch and protect(regression, old)
        and improved(report["human_mixed"]) and improved(report["synthetic"]["mixed"])
        and report["human_mixed"]["adapter"]["edits"] <= .9 * report["human_mixed"]["baseline"]["edits"]
        and report["human_mixed"]["adapter"]["exact"] >= report["human_mixed"]["baseline"]["exact"] + 3
        and all(not any(report["synthetic"][g][k] for k in ("new_noise","new_empty","new_corrections"))
                and report["synthetic"][g]["adapter"]["edits"] <= report["synthetic"][g]["baseline"]["edits"]
                for g in ("en","ru","noise")))
    report["status"] = "candidate_research_only" if report["screen_pass"] else "not_accepted"
    report["phase"] = "complete"
    import mlx.core as mx
    report["memory"] = ft.usage(mx)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-noncommercial", action="store_true")
    parser.add_argument("--output", type=Path, default=OUT)
    parser.add_argument("--mono-panel", type=Path, default=MONO)
    parser.add_argument("--synthetic", type=Path, default=SYNTHETIC)
    parser.add_argument("--phase", choices=("prepare","train"), required=True)
    a = parser.parse_args()
    if not a.allow_noncommercial:
        parser.error("CS-FLEURS: только некоммерческое исследование; требуется --allow-noncommercial")
    out = resolve_report_path(a.output)
    out.mkdir(parents=True, exist_ok=True)
    import fcntl
    with (out/"research.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        report = dict(product_switch=False, purpose="mixed_lora_research_v1", phase="prepare", status="incomplete")
        try:
            run(a,out,report)
        except (Exception, KeyboardInterrupt) as exc:
            report.update(status="blocked", error_type=type(exc).__name__)
            raise
        finally:
            atomic(out/"share.json", report)
            print("Для передачи:",out/"share.json",flush=True)


if __name__ == "__main__":
    main()
