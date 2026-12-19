#!/usr/bin/env python3
"""Инвентаризация метаданных Tatoeba, без аудио, модели и обучения.

Кандидаты не считаются проверенными эталонами. Отчёт не содержит текстов,
имён участников или отдельных записей, локальный индекс сохраняет атрибуцию.
"""
import argparse
import bz2
from collections import Counter, defaultdict
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import tarfile
import unicodedata
from urllib.request import Request, urlopen

from report_paths import REPORTS, resolve_report_path

BASE = "https://downloads.tatoeba.org/exports/"
FILES = {"audio": "sentences_with_audio.tar.bz2", **{
    lang: f"per_language/{lang}/{lang}_sentences_detailed.tsv.bz2" for lang in ("eng", "rus")}}
WORDS = re.compile(r"[A-Za-zА-Яа-яЁё]+(?:['’\-][A-Za-zА-Яа-яЁё]+)*")
LATIN = re.compile(r"[A-Za-z]")
CYRILLIC = re.compile(r"[А-Яа-яЁё]")
LICENSE = re.compile(r"cc[- ]by[- ](1\.0|2\.0|2\.5|3\.0|4\.0)(?:[- ]fr)?", re.I)


def allowed_license(value):
    value = value.strip().lower().replace("_", "-")
    if LICENSE.fullmatch(value) or value in {"cc0 1.0", "cc0-1.0"}:
        return True
    return bool(re.fullmatch(r"https?://creativecommons\.org/(?:licenses/by/(?:1\.0|2\.0|2\.5|3\.0|4\.0)(?:/fr)?|publicdomain/zero/1\.0)/?", value))


def classify(text, lang):
    text = unicodedata.normalize("NFC", text)
    if not text or len(text) > 160 or any(c in text for c in "[]{}<>\t\n\r"):
        return None
    if any(c.isalpha() and not (LATIN.fullmatch(c) or CYRILLIC.fullmatch(c)) for c in text):
        return None
    words = WORDS.findall(text)
    if not 1 <= len(words) <= 8:
        return None
    en, ru = bool(LATIN.search(text)), bool(CYRILLIC.search(text))
    if en and ru:
        # Только смешанная письменность; названия и заимствования тоже попадают сюда.
        category = "mixed_script_candidate"
    elif en and lang == "eng" or ru and lang == "rus":
        category = f"{lang}_" + ("one_word" if len(words) == 1 else "2_4_words" if len(words) <= 4 else "5_8_words")
    else:
        return None
    return category, " ".join(w.casefold().replace("’", "'") for w in words)


def fetch(cache, key, *, files=FILES):
    url = BASE + files[key]
    path = cache / Path(files[key]).name
    if not path.exists():
        tmp = path.with_suffix(path.suffix + ".part")
        print(f"Метаданные: {url}", flush=True)
        with urlopen(Request(url, headers={"User-Agent": "AI-Tutor-STT-data-inventory/1.0"}), timeout=90) as response, tmp.open("wb") as f:
            total = 0
            while chunk := response.read(1024 * 1024):
                total += len(chunk)
                if total > 100 * 1024 * 1024:
                    raise ValueError("Неожиданно большой файл метаданных")
                f.write(chunk)
        tmp.replace(path)
    with path.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    return path, dict(url=url, size=path.stat().st_size, sha256=digest)


def audio_index(path):
    data = defaultdict(list)
    licenses = Counter()
    with tarfile.open(path, "r:bz2") as archive:
        members = [m for m in archive if m.isfile() and m.name.endswith((".csv", ".tsv"))]
        if len(members) != 1 or members[0].size > 400 * 1024 * 1024:
            raise ValueError("Неожиданная структура таблицы аудио Tatoeba")
        with archive.extractfile(members[0]) as raw:
            for row in csv.reader(io.TextIOWrapper(raw, encoding="utf-8-sig", newline=""), delimiter="\t", quoting=csv.QUOTE_NONE):
                if len(row) != 5:
                    raise ValueError("Неожиданный формат таблицы аудио Tatoeba")
                sid, aid, speaker, license_, attribution = row
                if not sid.isdecimal() or not aid.isdecimal():
                    raise ValueError("Неожиданный ID записи Tatoeba")
                if not allowed_license(license_) or not speaker or speaker == "\\N":
                    # Не публикуем произвольные строки из метаданных как лицензии.
                    licenses["excluded"] += 1
                    continue
                licenses["eligible_metadata"] += 1
                data[sid].append((aid, speaker, license_, attribution))
    return data, dict(licenses)


def inventory(paths, output):
    audio, licensing = audio_index(paths["audio"])
    counts = defaultdict(Counter)
    unique = defaultdict(set)
    seen = set()
    local = output / "candidates.LOCAL.jsonl"
    tmp = local.with_suffix(".part")
    with tmp.open("w", encoding="utf-8") as f:
        for lang in ("eng", "rus"):
            print(f"Отбор {lang}: короткие тексты и авторы аудио", flush=True)
            with bz2.open(paths[lang], "rt", encoding="utf-8-sig", newline="") as records:
                for row in csv.reader(records, delimiter="\t", quoting=csv.QUOTE_NONE):
                    if len(row) != 6:
                        raise ValueError("Неожиданный формат подробной таблицы Tatoeba")
                    sid, language, text, author, _, _ = row
                    if language != lang or sid not in audio or not author or author == "\\N":
                        continue
                    result = classify(text, lang)
                    if result is None:
                        continue
                    category, normalized = result
                    for aid, speaker, license_, attribution in audio[sid]:
                        group = speaker.casefold()
                        key = (category, group, normalized)
                        if key in seen:
                            continue
                        seen.add(key)
                        counts[category][group] += 1
                        unique[category].add(normalized)
                        entry = dict(source="tatoeba", status="metadata_candidate", category=category,
                                     language=lang, sentence_id=sid, audio_id=aid, text=text,
                                     text_author=author, text_license="CC-BY-2.0-FR", audio_author=speaker,
                                     audio_license=license_, audio_attribution_url=attribution,
                                     audio_url=f"https://tatoeba.org/audio/download/{aid}")
                        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    tmp.replace(local)
    return dict(audio_metadata=licensing, bins={category: dict(
        candidates=sum(groups.values()), distinct_texts=len(unique[category]),
        contributor_groups=len(groups), max_20_per_group=sum(min(n, 20) for n in groups.values()),
        groups_with_10_or_more=sum(n >= 10 for n in groups.values()))
        for category, groups in sorted(counts.items())})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=REPORTS / "stt-data-inventory-v1")
    args = parser.parse_args()
    out = resolve_report_path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    cache = out / "metadata"
    cache.mkdir(exist_ok=True)
    paths, sources = {}, {}
    for key in FILES:
        paths[key], sources[key] = fetch(cache, key)
    report = dict(purpose="stt_data_inventory_v1", product_switch=False, sources=sources,
                  audio_downloaded=0, measured_durations=False, verified_transcripts=False,
                  **inventory(paths, out))
    target = out / "share.json"
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(target)
    print("Для передачи:", target, flush=True)


if __name__ == "__main__":
    main()
