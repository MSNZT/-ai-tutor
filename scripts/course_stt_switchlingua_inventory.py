#!/usr/bin/env python3
"""Инвентаризация SwitchLingua RU/EN перед исследовательской адаптацией.

Не обучает модель, не скачивает звук. Имена файлов — идентификаторы
сценария/реплики, а не идентификаторы дикторов. share.json содержит только
агрегаты; исходный CSV и манифест путей остаются локально.
"""
import argparse
import ast
from collections import Counter, defaultdict
import csv
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import sys
import tempfile

from report_paths import REPORTS, resolve_report_path

REPO = "Shelton1013/SwitchLingua_audio"
LICENSE = "CC-BY-NC-4.0"
ROOT = "Russian"
METADATA = "Russian.csv"
OUT = REPORTS / "stt-switchlingua-inventory-v1"
SCHEMA = "switchlingua-ru-inventory-v1"
AUDIO_SUFFIXES = {".m4a", ".wav", ".mp3", ".flac", ".ogg", ".opus"}
MAX_METADATA_BYTES = 16 * 1024 * 1024
MAX_ROWS = 100_000
# Пример реально наблюдаемого альтернативного файла: 13_2 2.m4a.
UTTERANCE = re.compile(r"^(\d+)_(\d+)(?:[ _-]\d+)?$")
PAIR = re.compile(r"^(\d+)_(\d+)$")
CONTEXT = re.compile(r"^\d+$")
SHA = re.compile(r"^[0-9a-f]{40}$")
RU = re.compile(r"[А-Яа-яЁё]")
EN = re.compile(r"[A-Za-z]")
SPEAKER_FIELDS = {
    "speaker", "speakerid", "speakername", "speakeridentifier", "reader",
    "readerid", "readername", "participant", "participantid", "recordingid",
    "recordingspeaker", "recordingspeakerid", "annotatedspeaker", "voiceid",
    "recordingspeakeridentifier", "speakerlabel", "speakerids",
}
KEY_FIELDS = {
    "id", "index", "contextid", "dialogueid", "conversationid", "scenarioid",
    "utteranceid", "turnid", "filename", "filepath", "audio", "audiopath",
}
TEXT_FIELDS = {
    "text", "transcript", "transcription", "utterance", "sentence", "content",
    "instances", "instance", "dialogue", "conversation", "response",
}


def field_name(value):
    return re.sub(r"[^a-z0-9]", "", value.lower())


def atomic(path, value):
    """Атомарная замена в том же каталоге, включая приватные файлы."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        tmp = Path(handle.name)
        try:
            handle.write(value)
            handle.flush()
            handle.close()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


def save_json(path, value):
    atomic(path, (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8"))


def audio_inventory(entries):
    """Только Russian/; не связывать номер сценария с диктором."""
    seen = set()
    groups = defaultdict(list)
    unmatched = 0
    files = []
    for entry in entries:
        name = entry["path"]
        p = PurePosixPath(name)
        if p.is_absolute() or ".." in p.parts or not p.parts or p.parts[0] != ROOT:
            raise ValueError("В листинге есть путь вне Russian/")
        if p.suffix.lower() not in AUDIO_SUFFIXES:
            continue
        if name in seen:
            raise ValueError("Повтор одного пути в листинге")
        seen.add(name)
        size = entry.get("size")
        if type(size) is not int or size < 0:
            size = None
        match = UTTERANCE.fullmatch(p.stem)
        key = (int(match[1]), int(match[2])) if match else None
        if key is None:
            unmatched += 1
        else:
            groups[key].append(name)
        files.append(dict(path=name, bytes=size, context=key[0] if key else None,
                          turn=key[1] if key else None))
    files.sort(key=lambda f: f["path"])
    known_size = [f["bytes"] for f in files if f["bytes"] is not None]
    contexts = {key[0] for key in groups}
    summary = dict(
        audio_files=len(files), known_size_files=len(known_size),
        known_size_bytes=sum(known_size), context_ids=len(contexts),
        unique_context_turn_keys=len(groups), ambiguous_context_turn_keys=sum(
            len(paths) > 1 for paths in groups.values()),
        files_without_context_turn=unmatched,
        formats=dict(sorted(Counter(PurePosixPath(f["path"]).suffix.lower() for f in files).items())),
        recorded_speakers=None, durations_known=False,
    )
    return summary, files, groups


def read_csv(raw):
    if not raw or len(raw) > MAX_METADATA_BYTES:
        raise ValueError("Russian.csv пуст или слишком велик для инвентаризации")
    source = raw.decode("utf-8-sig")
    csv.field_size_limit(MAX_METADATA_BYTES)
    # Не используем догадки Sniffer по смешанному тексту: проверяем стандартный
    # CSV, а если в заголовке действительно другой разделитель — распознаём его.
    reader = csv.reader(io.StringIO(source, newline=""), strict=True)
    header = next(reader, None)
    if header and len(header) == 1:
        for delimiter in ("\t", ";"):
            if delimiter in header[0]:
                reader = csv.reader(io.StringIO(source, newline=""), delimiter=delimiter, strict=True)
                header = next(reader, None)
                break
    if not header:
        raise ValueError("Нет заголовка Russian.csv")
    # pandas нередко записывает безымянный индекс; не теряем его.
    header = [x.strip() or f"(unnamed:{i})" for i, x in enumerate(header)]
    if any(len(x) > 128 for x in header) or len(set(header)) != len(header):
        raise ValueError("Слишком длинные или повторяющиеся имена столбцов")
    rows = []
    blank = 0
    for row in reader:
        if not row or all(not x.strip() for x in row):
            blank += 1
            continue
        if len(row) != len(header):
            raise ValueError("Число полей строки не совпало с заголовком")
        if len(rows) >= MAX_ROWS:
            raise ValueError("Превышено ограничение числа строк метаданных")
        rows.append(row)
    if not rows:
        raise ValueError("В Russian.csv нет записей")
    return header, rows, blank


def shape(value):
    """Тип и размер структуры, без передачи её содержимого."""
    if value[:1] not in ("[", "{"):
        return "scalar", None, {}
    try:
        data = json.loads(value)
    except (ValueError, RecursionError):
        # CSV из pandas может содержать repr списка/словаря, а не JSON.
        # Никакого eval. Ограничиваем размер перед разбором литерала.
        if len(value) > 65536:
            return "non_json_structure", None, {}
        try:
            data = ast.literal_eval(value)
        except (ValueError, SyntaxError, RecursionError, TypeError, MemoryError):
            return "non_json_structure", None, {}
    # Сообщаем только известные имена структурных полей, не значения и не
    # произвольные ключи, в которых может оказаться имя человека.
    def relevant_keys(items):
        counts = Counter()
        for item in items:
            if isinstance(item, dict):
                for key in item:
                    if isinstance(key, str) and field_name(key) in (
                        SPEAKER_FIELDS | TEXT_FIELDS | KEY_FIELDS
                    ):
                        counts[key] += 1
        return dict(counts)

    if isinstance(data, list):
        types = {type(x).__name__ for x in data}
        kind = "list:" + ("+".join(sorted(types)) if types else "empty")
        return kind, len(data), relevant_keys(data)
    if isinstance(data, dict):
        return "object", len(data), relevant_keys([data])
    return "non_json_structure", None, {}


def column_inventory(header, rows, groups, files):
    contexts = {key[0] for key in groups}
    unique_pairs = {key for key, names in groups.items() if len(names) == 1}
    paths, basenames = {f["path"] for f in files}, Counter(
        PurePosixPath(f["path"]).name for f in files)
    columns = []
    for index, name in enumerate(header):
        values = [row[index].strip() for row in rows if row[index].strip()]
        kinds = Counter()
        list_lengths = Counter()
        nested_fields = Counter()
        matched_contexts, matched_pairs = set(), set()
        context_rows = pair_rows = ambiguous_pair_rows = path_rows = 0
        ru_en_rows = 0
        for value in values:
            kind, length, fields = shape(value)
            kinds[kind] += 1
            nested_fields.update(fields)
            if kind.startswith("list:"):
                list_lengths[str(length) if length <= 20 else "21+"] += 1
            ru_en_rows += bool(RU.search(value) and EN.search(value))
            if len(value) <= 64 and CONTEXT.fullmatch(value):
                n = int(value)
                if n in contexts:
                    matched_contexts.add(n)
                    context_rows += 1
            # Имя/ID совпадают только как целое поле. Русскую фразу с числом
            # здесь никогда не интерпретируем как идентификатор.
            p = PurePosixPath(value) if len(value) <= 256 else None
            if p is not None and not p.is_absolute() and ".." not in p.parts:
                if value in paths or (len(p.parts) == 1 and basenames[value] == 1):
                    path_rows += 1
                pair = PAIR.fullmatch(p.stem if p.suffix.lower() in AUDIO_SUFFIXES else value) if len(value) <= 64 else None
                if pair:
                    key = (int(pair[1]), int(pair[2]))
                    if key in unique_pairs:
                        matched_pairs.add(key)
                        pair_rows += 1
                    elif key in groups:
                        ambiguous_pair_rows += 1
        normalized = field_name(name)
        columns.append(dict(
            name=name, nonempty=len(values), distinct=len(set(values)),
            roles=[role for role, options in (("possible_speaker", SPEAKER_FIELDS),
                                              ("possible_key", KEY_FIELDS),
                                              ("possible_text", TEXT_FIELDS)) if normalized in options],
            mixed_script_cells=ru_en_rows, shapes=dict(sorted(kinds.items())),
            list_lengths=dict(sorted(list_lengths.items())), nested_known_fields=dict(sorted(nested_fields.items())),
            matching_context_rows=context_rows, matching_distinct_contexts=len(matched_contexts),
            unique_pair_match_rows=pair_rows, unique_pair_match_keys=len(matched_pairs),
            ambiguous_pair_match_rows=ambiguous_pair_rows, exact_path_match_rows=path_rows,
        ))
    return columns


def inspect(raw, entries, revision):
    audio, files, groups = audio_inventory(entries)
    header, rows, blank = read_csv(raw)
    columns = column_inventory(header, rows, groups, files)
    contexts = {k[0] for k in groups}
    # Индекс строки — только диагностическая гипотеза, не связь с аудио.
    n = len(rows)
    candidates = [c["name"] for c in columns if "possible_speaker" in c["roles"] and c["nonempty"]]
    blockers = ["Не подтверждены реальные ID дикторов (а не персонажей сценария).",
                "Не проверено дословное соответствие записи и текста.",
                "Не установлено однозначное соответствие CSV ↔ файлы реплик."]
    if not audio["audio_files"]:
        blockers.append("Нет поддерживаемых аудиофайлов Russian/.")
    if audio["ambiguous_context_turn_keys"]:
        blockers.append("Есть несколько файлов для одной пары сценарий/реплика; нужен явный выбор или исключение.")
    report = dict(
        protocol=SCHEMA, status="inventory_only", repository=REPO, revision=revision,
        license=LICENSE, noncommercial_only=True, metadata_sha256=hashlib.sha256(raw).hexdigest(),
        metadata_bytes=len(raw), audio_index_sha256=hashlib.sha256(
            json.dumps(files, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest(),
        audio=audio, csv=dict(rows=n, blank_rows=blank, columns=columns),
        row_index_hypotheses=dict(zero_based_context_overlap=sum(0 <= k < n for k in contexts),
                                  one_based_context_overlap=sum(1 <= k <= n for k in contexts)),
        possible_speaker_columns=candidates, speaker_split_verified=False,
        transcript_mapping_verified=False, verbatim_verified=False,
        ready_to_train=False, blockers=blockers, downloaded_audio_files=0,
    )
    return report, files


def fetch(revision):
    # Только два запроса к метаданным и листинг, никаких snapshot_download,
    # API STT, моделей, других языков или аудиозаписей.
    from huggingface_hub import HfApi, get_token, hf_hub_download

    if not get_token():
        raise PermissionError("Не найден локальный HF-токен. Прими условия датасета и выполни hf auth login.")
    api = HfApi()
    sha = api.dataset_info(REPO, revision=revision, token=True).sha
    if not isinstance(sha, str) or not SHA.fullmatch(sha):
        raise ValueError("Не удалось закрепить SHA ревизии SwitchLingua")
    if revision is not None and sha != revision:
        raise ValueError("Ревизия отличается от ранее закреплённой")
    entries = []
    for item in api.list_repo_tree(REPO, path_in_repo=ROOT, recursive=True,
                                   repo_type="dataset", revision=sha, token=True):
        if PurePosixPath(item.path).suffix.lower() in AUDIO_SUFFIXES:
            entries.append(dict(path=item.path, size=getattr(item, "size", None)))
    print(f"Закреплена ревизия {sha}; файлов audio в Russian/: {len(entries)}", flush=True)
    cached = Path(hf_hub_download(REPO, METADATA, repo_type="dataset", revision=sha, token=True))
    if cached.stat().st_size > MAX_METADATA_BYTES:
        raise ValueError("Размер Russian.csv превышает защитный лимит")
    raw = cached.read_bytes()
    # Ни один файл аудио не загружается. Таблица будет сохранена после проверки.
    return sha, raw, entries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-noncommercial", action="store_true",
                        help="Подтверждаю исключительно некоммерческое исследование и условия доступа")
    parser.add_argument("--output", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.allow_noncommercial:
        parser.error("Нужно явное согласие --allow-noncommercial; коммерческое использование не допускается")
    output = resolve_report_path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    share = output / "share.json"
    previous = None
    if share.exists():
        previous = json.loads(share.read_text(encoding="utf-8"))
        if previous.get("protocol") != SCHEMA or previous.get("repository") != REPO or not SHA.fullmatch(str(previous.get("revision"))):
            raise ValueError("Выходной каталог занят другим отчётом")
    print("Только Russian.csv и список файлов Russian/; без аудио и моделей.", flush=True)
    try:
        revision, raw, entries = fetch(previous["revision"] if previous else None)
    except PermissionError as exc:
        sys.exit(str(exc))
    except Exception as exc:
        # Не печатаем HTTP-запрос, заголовки, токены или содержимое gated-файлов.
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status in (401, 403) or type(exc).__name__ == "GatedRepoError":
            sys.exit("Нет доступа к SwitchLingua: проверь условия на HF и разрешение локального read-токена. "
                     "Токен никому не отправляй.")
        sys.exit(f"Инвентаризация не завершена ({type(exc).__name__}"
                 + (f", HTTP {status}" if status is not None else "") + "). Проверь сеть и доступ.")
    report, files = inspect(raw, entries, revision)
    if previous and any(previous.get(k) != report[k] for k in ("metadata_sha256", "audio_index_sha256")):
        raise ValueError("Метаданные или листинг изменились при той же закреплённой ревизии")
    atomic(output / "Russian.LOCAL.csv", raw)
    save_json(output / "audio-index.LOCAL.json", dict(revision=revision, files=files))
    save_json(share, report)
    print(f"CSV: {report['csv']['rows']} строк, {len(report['csv']['columns'])} столбцов. "
          f"Аудио: {report['audio']['audio_files']}; контекстов: {report['audio']['context_ids']}. "
          "Обучение не запущено.", flush=True)
    print(f"Для передачи только: {share}", flush=True)


if __name__ == "__main__":
    main()
