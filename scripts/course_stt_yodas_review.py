#!/usr/bin/env python3
"""YODAS: ограниченная добыча RU/EN и обязательный локальный аудит; без обучения."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import subprocess
import tarfile
import tempfile
import unicodedata
import wave
import webbrowser
import array
import sys

from report_paths import REPORTS, resolve_report_path

REPO = "espnet/yodas1.1"
PARTS = ("ru001", "ru000")
OUT = REPORTS / "stt-yodas-review-v1"
SCHEMA = "yodas-review-v1"
RATE = 16000
MAX_SECONDS = 20
MAX_MEMBER = 8 * 1024**2
MIB = 1024**2
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,160}$")
WORD = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)*|[А-Яа-яЁё]+")
TUTOR = re.compile(r"английск|произнош|произнос|перевод|как\s+сказ|как\s+говор|что\s+знач|означа|глагол|грамматик|слово|фраз[ауые]|выражени|пример|правильно", re.I)
KINDS = ("short_insert", "phrase_insert", "en_first")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def get(path):
    return json.loads(path.read_text(encoding="utf-8"))


def atomic(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=".tmp-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def rank(value):
    return digest((SCHEMA + str(value)).encode())


def clean_text(text):
    return unicodedata.normalize("NFC", " ".join(text.split()))


def mixed_kind(text):
    if not 6 <= len(text) <= 260 or re.search(r"https?://|www\.|[@<>\[\]{}]", text, re.I):
        return None
    if any(c.isalpha() and not re.fullmatch(r"[A-Za-zА-Яа-яЁё]", c) for c in text):
        return None
    words = WORD.findall(text)
    en = [w for w in words if w[0].isascii()]
    ru = [w for w in words if not w[0].isascii()]
    if not en or not ru:
        return None
    # Это фильтр письменностей, а не определение фактически произнесённого языка.
    if words[0][0].isascii():
        return "en_first"
    return "short_insert" if len(en) <= 2 else "phrase_insert"


def source_group(uid):
    # Формат из публичного примера YODAS: VIDEO-SEG-START-END.
    # ID непрозрачный; не пытаемся восстановить URL и личность говорящего.
    if not ID_RE.fullmatch(uid):
        return None
    fields = uid.rsplit("-", 3)
    if len(fields) != 4 or not fields[0] or not all(x.isdigit() for x in fields[1:]):
        return None
    return fields[0]


def parse_text(raw, archive):
    rows, counts = [], Counter()
    seen = set()
    for line in raw.decode("utf-8-sig").splitlines():
        p = line.split(maxsplit=1)
        if not p:
            continue
        counts["rows"] += 1
        if len(p) != 2 or not ID_RE.fullmatch(p[0]):
            counts["malformed"] += 1
            continue
        uid, text = p[0], clean_text(p[1])
        if uid in seen:
            raise ValueError("Повтор ID в текстовом файле; соответствие аудио неоднозначно")
        seen.add(uid)
        kind = mixed_kind(text)
        if not kind:
            continue
        group = source_group(uid)
        if group is None:
            counts["unknown_group"] += 1
            continue
        rows.append(dict(uid=uid, group=group, text=text, kind=kind,
                         tutor=bool(TUTOR.search(text)), archive=archive))
        counts["mixed_text"] += 1
        counts["tutor_candidates"] += bool(TUTOR.search(text))
    return rows, counts


def select_rows(rows, n, per_group=3):
    """Письменность/контекст только отбор. Баланс типов и ограничение по видео."""
    buckets = defaultdict(list)
    for r in rows:
        buckets[r["kind"]].append(r)
    for k in buckets:
        buckets[k].sort(key=lambda r: (not r["tutor"], rank(r["uid"])), reverse=True)
    chosen, groups, texts, ids = [], Counter(), set(), set()
    while len(chosen) < n:
        before = len(chosen)
        for k in KINDS:
            if len(chosen) == n:
                break
            pool = buckets[k]
            while pool:
                r = pool.pop()
                key = r["text"].casefold()
                if groups[r["group"]] >= per_group or key in texts or r["uid"] in ids:
                    continue
                chosen.append(r)
                texts.add(key)
                ids.add(r["uid"])
                groups[r["group"]] += 1
                break
        if len(chosen) == before:
            break
    return chosen


def choose_archives(entries, candidates, budget, max_archives):
    """Ограничение по объявленному сжатому объёму, не по размеру PCM."""
    by_archive = defaultdict(list)
    for r in candidates:
        by_archive[r["archive"]].append(r)
    chosen, used = [], 0
    groups = set()
    remaining = list(entries)
    while len(chosen) < max_archives:
        options = [e for e in remaining if by_archive[e["audio"]] and used + e["audio_bytes"] <= budget]
        if not options:
            break
        def weight(e):
            rows = by_archive[e["audio"]]
            distinct = {r["group"] for r in rows} - groups
            tut = {r["group"] for r in rows if r["tutor"]} - groups
            return (-len(tut), -len(distinct), -min(len(rows), 200), e["audio_bytes"], e["audio"])
        e = min(options, key=weight)
        chosen.append(e)
        used += e["audio_bytes"]
        groups.update(r["group"] for r in by_archive[e["audio"]])
        remaining.remove(e)
    return chosen


def files_for(api, revision):
    by_part = defaultdict(list)
    for part in PARTS:
        files = {f.path: f.size for f in api.list_repo_tree(
            REPO, path_in_repo=f"data/{part}", recursive=True,
            repo_type="dataset", revision=revision)
            if isinstance(getattr(f, "size", None), int) and f.size > 0}
        for path, size in files.items():
            match = re.fullmatch(rf"data/{part}/text/(\d{{8}})\.txt", path)
            if match:
                audio = f"data/{part}/audio/{match[1]}.tar.gz"
                if audio in files:
                    by_part[part].append(dict(part=part, text=path, text_bytes=size,
                                              audio=audio, audio_bytes=files[audio]))
        if not by_part[part]:
            print(f"{part}: пар text/audio по проверенной схеме не найдено", flush=True)
    return by_part


def scan_entries(by_part, budget, max_files):
    # Распределённая детерминированная выборка между обоими manual-caption разделами.
    pools = {p: sorted(by_part[p], key=lambda e: rank(e["text"]), reverse=True) for p in PARTS}
    used, chosen = 0, []
    while len(chosen) < max_files:
        before = len(chosen)
        for p in PARTS:
            if len(chosen) >= max_files:
                break
            while pools[p]:
                e = pools[p].pop()
                if used + e["text_bytes"] <= budget:
                    used += e["text_bytes"]
                    chosen.append(e)
                    break
        if before == len(chosen):
            break
    return chosen


def download(out, revision, remote, expected):
    from huggingface_hub import hf_hub_download
    # local_dir: большие архивы не дублируются в основном HF model cache.
    p = Path(hf_hub_download(REPO, remote, revision=revision, repo_type="dataset",
                             token=False, local_dir=out/"downloads"))
    if p.stat().st_size != expected:
        raise ValueError("Размер загруженного файла не совпал с закреплённым индексом")
    return p


def scan(args, out, report):
    from huggingface_hub import HfApi
    path = out/"scan.LOCAL.json"
    if path.exists():
        data = get(path)
        if data.get("schema") != SCHEMA or data.get("repo") != REPO:
            raise ValueError("Неподдерживаемая версия плана")
        # Не менять уже выданную панель или принятые решения.
        report.update(data["summary"])
        print("Переиспользован закреплённый scan. Для другого лимита — новый --output.", flush=True)
        return
    api = HfApi()
    info = api.dataset_info(REPO, token=False)
    revision = info.sha
    if not re.fullmatch(r"[a-f0-9]{40}", revision or ""):
        raise ValueError("Не удалось закрепить ревизию YODAS")
    card = info.card_data
    license_id = card.get("license") if isinstance(card,dict) else getattr(card, "license", None)
    if isinstance(license_id,list) and len(license_id)==1:
        license_id = license_id[0]
    if not license_id:
        from huggingface_hub import hf_hub_download
        readme=Path(hf_hub_download(REPO,"README.md",revision=revision,repo_type="dataset",
                                     token=False,local_dir=out/"downloads"))
        raw=readme.read_text(encoding="utf-8-sig")
        # Fallback только к явному полю лицензии во front matter закреплённой ревизии.
        front=raw.split("---",2)
        if len(front)==3 and not front[0].strip():
            m=re.search(r"^license:\s*['\"]?(cc-by-[34]\.0)['\"]?\s*$",front[1],re.M)
            license_id=m[1] if m else None
    if license_id not in ("cc-by-4.0", "cc-by-3.0"):
        raise ValueError("Лицензия карточки не подтверждена как CC BY")
    report.update(revision=revision, dataset_license=license_id)
    by_part = files_for(api, revision)
    entries = scan_entries(by_part, args.text_mib*MIB, args.text_files)
    if not entries:
        raise ValueError("Нет пар метаданных и аудио в выбранном лимите")
    candidates, counts = [], Counter()
    for i, e in enumerate(entries, 1):
        p = download(out, revision, e["text"], e["text_bytes"])
        raw = p.read_bytes()
        rows, stats = parse_text(raw, e["audio"])
        e["text_sha256"] = digest(raw)
        candidates.extend(rows)
        counts.update(stats)
        report.update(metadata_files=i, metadata_bytes=sum(x["text_bytes"] for x in entries[:i]),
                      text_counts=dict(counts))
        print(f"Тексты {i}/{len(entries)}: mixed {counts['mixed_text']}, учебные кандидаты {counts['tutor_candidates']}", flush=True)
    chosen = choose_archives(entries, candidates, args.audio_mib*MIB, args.archives)
    planned = select_rows([r for r in candidates if r["archive"] in {e["audio"] for e in chosen}],
                          args.limit*3)
    report.update(metadata_files=len(entries), source_pairs={p:len(by_part[p]) for p in PARTS},
                  text_counts=dict(counts), unique_video_groups=len({r["group"] for r in candidates}),
                  planned_archives=len(chosen), planned_audio_bytes=sum(e["audio_bytes"] for e in chosen),
                  planned_candidates=len(planned), planned_tutor_candidates=sum(r["tutor"] for r in planned),
                  planned_groups=len({r["group"] for r in planned}), review_target=args.limit,
                  planned_kinds=dict(Counter(r["kind"] for r in planned)))
    minimum = min(50, args.limit)
    if not chosen or not planned:
        report["status"] = "no_candidates_in_budget"
    elif len(planned)<minimum or report["planned_groups"]<(minimum+2)//3:
        report["status"] = "insufficient_candidates"
        print("Недостаточно разнообразных кандидатов в лимите. Аудио не загружаем.",flush=True)
    else:
        report["status"] = "metadata_ready"
        print(f"План: {len(planned)} кандидатов; {len(chosen)} архив(а), {report['planned_audio_bytes']/MIB:.1f} MiB сжатого аудио.", flush=True)
    atomic(path, dict(schema=SCHEMA, repo=REPO, revision=revision, dataset_license=license_id,
                      target=args.limit, entries=chosen, candidates=planned, summary=dict(report)))
    print("Аудио не скачивалось. Следующая фаза prepare — только после оценки объёма.", flush=True)


def decode_member(payload, suffix, dst):
    # Seekable input: не повторяем ошибку обработки M4A через pipe:0.
    with tempfile.NamedTemporaryFile(suffix=suffix, dir=dst.parent) as tmp:
        tmp.write(payload)
        tmp.flush()
        try:
            result = subprocess.run(
                ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", tmp.name,
                 "-vn", "-map", "0:a:0", "-ac", "1", "-ar", str(RATE),
                 "-t", str(MAX_SECONDS+.1), "-f", "s16le", "pipe:1"],
                capture_output=True, check=True, timeout=30)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            return None, "decode_error"
    pcm = result.stdout
    seconds = len(pcm)/(2*RATE)
    if len(pcm)%2 or not .5 <= seconds <= MAX_SECONDS:
        return None, "duration"
    samples = array.array("h")
    samples.frombytes(pcm)
    if sys.byteorder != "little":
        samples.byteswap()
    if max(samples)-min(samples) < 100:
        return None, "flat"
    work = dst.with_suffix(".tmp.wav")
    with wave.open(str(work), "wb") as w:
        w.setparams((1,2,RATE,0,"NONE","not compressed"))
        w.writeframes(pcm)
    work.replace(dst)
    return dict(seconds=seconds, pcm_sha256=digest(pcm), wav_sha256=file_sha(dst)), None


def extract_archive(out, data, entry, rows):
    path = download(out, data["revision"], entry["audio"], entry["audio_bytes"])
    targets = {r["uid"]:r for r in rows}
    extracted, seen, rejected = {}, set(), Counter()
    audio_dir = out/"audio"
    audio_dir.mkdir(exist_ok=True)
    # Не extractall: произвольные пути и ссылки из tar не записываются на диск.
    with tarfile.open(path, "r|gz") as tar:
        for member in tar:
            src = PurePosixPath(member.name)
            uid = src.stem
            if uid not in targets or not member.isfile():
                continue
            if uid in seen:
                extracted.pop(uid, None)
                rejected["duplicate_member"] += 1
                continue
            seen.add(uid)
            if not 0 < member.size <= MAX_MEMBER:
                rejected["member_size"] += 1
                continue
            f = tar.extractfile(member)
            if f is None:
                rejected["missing_member"] += 1
                continue
            payload = f.read(MAX_MEMBER+1)
            if len(payload) != member.size:
                rejected["incomplete_member"] += 1
                continue
            sid = "yd-" + rank(uid)[:24]
            wav = audio_dir/(sid+".wav")
            stats, reason = decode_member(payload, src.suffix[:12], wav)
            if reason:
                rejected[reason] += 1
                continue
            extracted[uid] = dict(targets[uid], id=sid, audio="audio/"+wav.name, **stats,
                                  source=REPO, revision=data["revision"], dataset_license=data["dataset_license"],
                                  source_text_file=entry["text"], source_text_sha256=entry["text_sha256"],
                                  label_kind="caption_unverified", source_group_kind="opaque_video_not_speaker",
                                  attribution_status="not_verified_per_source")
    rejected["missing_member"] += len(targets.keys()-seen)
    return list(extracted.values()), dict(rejected)


def prepare(out, report):
    scanfile = out/"scan.LOCAL.json"
    data = get(scanfile)
    report.update(data["summary"])
    report["phase"] = "prepare"
    if (data["schema"] != SCHEMA or data["repo"] != REPO or not data["entries"]
            or data["summary"].get("status")!="metadata_ready"):
        raise ValueError("Нет достаточного плана: сначала scan с подходящими лимитами и новым --output")
    panel = out/"panel.LOCAL.json"
    if panel.exists():
        old = get(panel)
        if old.get("schema") != SCHEMA or old.get("scan_sha256") != file_sha(scanfile):
            raise ValueError("Панель не совпадает с закреплённым планом")
        report.update(old.get("summary",{}))
        report["status"] = "review_ready"
        report["review_count"] = len(old["rows"])
        report["review_video_groups"] = len({r["group"] for r in old["rows"]})
        report["review_kinds"] = dict(Counter(r["kind"] for r in old["rows"]))
        return
    fingerprint = file_sha(scanfile)
    rows, rejected = [], Counter()
    for i, entry in enumerate(data["entries"],1):
        checkpoint = out/"journal"/(rank(entry["audio"])+".LOCAL.json")
        if checkpoint.exists():
            result = get(checkpoint)
            if result["scan_sha256"] != fingerprint:
                raise ValueError("План изменён")
        else:
            print(f"Аудио {i}/{len(data['entries'])}: {entry['audio_bytes']/MIB:.1f} MiB, только выбранный архив", flush=True)
            selected = [r for r in data["candidates"] if r["archive"] == entry["audio"]]
            converted, reasons = extract_archive(out, data, entry, selected)
            result = dict(scan_sha256=fingerprint, rows=converted, rejected=reasons)
            atomic(checkpoint,result)
        rows.extend(result["rows"])
        rejected.update(result["rejected"])
        report.update(processed_archives=i, decoded=len(rows), audio_rejected=dict(rejected))
        print(f"Декодировано {len(rows)}, отказы: {dict(rejected)}", flush=True)
    # Повтор одного и того же звука не должен занимать несколько мест в аудите.
    unique = {}
    for r in sorted(rows,key=lambda x:(not x["tutor"],rank(x["uid"]))):
        unique.setdefault(r["pcm_sha256"],r)
    final = select_rows(list(unique.values()), data["target"])
    if not final:
        report["status"] = "no_reviewable_audio"
        return
    report.update(status="review_ready",review_count=len(final),
                  review_tutor_candidates=sum(r["tutor"] for r in final),
                  review_video_groups=len({r["group"] for r in final}),
                  duplicate_pcm=len(rows)-len(unique),
                  review_kinds=dict(Counter(r["kind"] for r in final)))
    atomic(panel, dict(schema=SCHEMA, scan_sha256=fingerprint, rows=final, summary=dict(report)))


def validate_decision(row, decision):
    action = decision.get("action")
    if action not in ("accept","edit","reject","unclear","clipped"):
        raise ValueError("Неизвестное решение")
    if decision.get("wav_sha256") != row["wav_sha256"]:
        raise ValueError("Не совпадает версия аудио")
    if decision.get("listened") is not True:
        raise ValueError("Сначала дослушай запись")
    text = clean_text(decision.get("text", "")) if isinstance(decision.get("text"),str) else ""
    if action == "accept":
        if text != row["text"]:
            raise ValueError("Для изменённой транскрипции выбери исправление")
    elif action == "edit":
        if mixed_kind(text) is None or text == row["text"]:
            raise ValueError("Исправление должно содержать фактически произнесённые RU/EN слова")
    else:
        text = ""
    return dict(action=action, text=text, listened=True, wav_sha256=row["wav_sha256"],
                timestamp=datetime.now(timezone.utc).isoformat())


def export_reviews(out, panel, decisions):
    approved, rejected, seen_text = [], Counter(), set()
    for row in panel["rows"]:
        d = decisions.get(row["id"])
        if not d:
            continue
        # Каждое решение относится к конкретному PCM и актуальному тексту.
        check = validate_decision(row,d)
        rejected[check["action"]] += 1
        if check["action"] in ("accept","edit"):
            key = check["text"].casefold()
            if key in seen_text:
                rejected["duplicate_corrected_text"] += 1
                continue
            seen_text.add(key)
            approved.append(dict(row, text=check["text"], kind=mixed_kind(check["text"]),
                                 label_kind="human_reviewed", review=d))
    atomic(out/"approved.LOCAL.json",dict(schema=panel.get("schema",SCHEMA),
           panel_sha256=file_sha(out/"panel.LOCAL.json"), rows=approved, training_ready=False))
    report = get(out/"share.json") if (out/"share.json").exists() else {}
    report.update(status="review_in_progress" if len(decisions)<len(panel["rows"]) else "review_complete",
                  review_count=len(panel["rows"]), reviewed=len(decisions), approved=len(approved),
                  review_decisions=dict(rejected), approved_video_groups=len({r["group"] for r in approved}),
                  approved_kinds=dict(Counter(r["kind"] for r in approved)), training_ready=False,
                  attribution_verified_per_source=False)
    if any("prior_index" in r for r in panel["rows"]):
        prior_rows=[r for r in panel["rows"] if r.get("prior_index") is not None]
        report["prior_pair_decisions"]=dict(Counter(decisions[r["id"]]["action"] for r in prior_rows if r["id"] in decisions))
        report["approved_prior_pairs"]=sum(r.get("prior_index") is not None for r in approved)
    atomic(out/"share.json",report)


def review(out, port, schema=SCHEMA):
    panel = get(out/"panel.LOCAL.json")
    if panel["schema"] != schema or panel["scan_sha256"] != file_sha(out/"scan.LOCAL.json"):
        raise ValueError("Панель не совпадает с закреплённым планом")
    rows = {r["id"]:r for r in panel["rows"]}
    if len(rows) != len(panel["rows"]):
        raise ValueError("Дублирование ID панели")
    for r in rows.values():
        p = (out/r["audio"]).resolve()
        if not p.is_relative_to(out/"audio") or file_sha(p)!=r["wav_sha256"]:
            raise ValueError("Аудио изменилось после подготовки")
        if r.get("comparison_audio"):
            p = (out/r["comparison_audio"]).resolve()
            if not p.is_relative_to(out/"audio") or file_sha(p)!=r["comparison_sha256"]:
                raise ValueError("Аудио сравнения изменилось после подготовки")
    decision_path = out/"decisions.LOCAL.json"
    panel_sha = file_sha(out/"panel.LOCAL.json")
    state = get(decision_path) if decision_path.exists() else dict(panel_sha256=panel_sha, decisions={})
    if state["panel_sha256"] != panel_sha or not set(state["decisions"]) <= set(rows):
        raise ValueError("Решения относятся к другому набору")
    for sid,d in state["decisions"].items():
        validate_decision(rows[sid],d)
    export_reviews(out,panel,state["decisions"])
    token = secrets.token_urlsafe(24)
    html = Path(__file__).with_name("stt_yodas_review.html").read_bytes()
    class Handler(BaseHTTPRequestHandler):
        def reply(self, body, content_type, status=200, headers=None):
            self.send_response(status)
            self.send_header("Content-Type",content_type)
            self.send_header("Content-Length",str(len(body)))
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; media-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            for name,value in (headers or {}).items():
                self.send_header(name,value)
            self.end_headers()
            self.wfile.write(body)
        def json(self, data, status=200):
            self.reply(json.dumps(data,ensure_ascii=False).encode(),"application/json; charset=utf-8",status)
        def host_ok(self):
            return self.headers.get("Host")==f"127.0.0.1:{self.server.server_port}"
        def do_GET(self):
            if not self.host_ok():
                self.send_error(403)
                return
            if self.path == "/":
                self.reply(html,"text/html; charset=utf-8")
            elif self.path == "/api/panel":
                self.json(dict(token=token,rows=[{k:r[k] for k in ("id","text","kind","seconds","tutor","wav_sha256","comparison_label","edge_status","margin_left_ms","margin_right_ms") if k in r} for r in panel["rows"]],
                               decisions=state["decisions"]))
            elif (self.path.startswith("/audio/") or self.path.startswith("/comparison/")) and self.path.rsplit("/",1)[-1] in rows:
                r = rows[self.path.rsplit("/",1)[-1]]
                field = "comparison_audio" if self.path.startswith("/comparison/") else "audio"
                if field not in r:
                    self.send_error(404)
                    return
                body = (out/r[field]).read_bytes()
                range_header=self.headers.get("Range")
                if range_header:
                    m=re.fullmatch(r"bytes=(\d*)-(\d*)",range_header)
                    if not m or not (m[1] or m[2]):
                        self.reply(b"","audio/wav",416,{"Content-Range":f"bytes */{len(body)}"})
                        return
                    if m[1]:
                        lo=int(m[1]); hi=min(int(m[2]) if m[2] else len(body)-1,len(body)-1)
                    else:
                        lo=max(0,len(body)-int(m[2])); hi=len(body)-1
                    if hi<lo or lo>=len(body):
                        self.reply(b"","audio/wav",416,{"Content-Range":f"bytes */{len(body)}"})
                        return
                    self.reply(body[lo:hi+1],"audio/wav",206,
                               {"Accept-Ranges":"bytes","Content-Range":f"bytes {lo}-{hi}/{len(body)}"})
                else:
                    self.reply(body,"audio/wav",headers={"Accept-Ranges":"bytes"})
            else:
                self.send_error(404)
        def do_POST(self):
            origin=f"http://127.0.0.1:{self.server.server_port}"
            if not self.host_ok() or self.path!="/api/decision" or self.headers.get("Origin")!=origin:
                self.send_error(403)
                return
            try:
                n=int(self.headers.get("Content-Length","0"))
                if not 0<n<=8192 or self.headers.get("Content-Type","").split(";")[0]!="application/json":
                    raise ValueError("Некорректный запрос")
                request=json.loads(self.rfile.read(n))
                if request.get("token")!=token:
                    self.send_error(403)
                    return
                sid=request["id"]
                d=validate_decision(rows[sid],request)
                new=dict(state["decisions"],**{sid:d})
                atomic(decision_path,dict(panel_sha256=panel_sha,decisions=new))
                state["decisions"]=new
                export_reviews(out,panel,new)
                self.json(dict(ok=True,reviewed=len(new)))
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                self.json(dict(error=str(exc)),400)
        def log_message(self, fmt, *args):
            pass
    with HTTPServer(("127.0.0.1",port),Handler) as server:
        url=f"http://127.0.0.1:{server.server_port}/"
        print("Локальная проверка:",url,"— Ctrl+C для остановки; решения сохраняются сразу.",flush=True)
        webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase",choices=("scan","prepare","review"))
    parser.add_argument("--output",type=Path,default=OUT)
    parser.add_argument("--limit",type=int,default=72)
    parser.add_argument("--text-files",type=int,default=24)
    parser.add_argument("--text-mib",type=int,default=32)
    parser.add_argument("--audio-mib",type=int,default=1280)
    parser.add_argument("--archives",type=int,default=2)
    parser.add_argument("--port",type=int,default=0)
    args=parser.parse_args()
    if not (1<=args.limit<=400 and 1<=args.text_files<=200 and 1<=args.text_mib<=256
            and 1<=args.audio_mib<=8192 and 1<=args.archives<=8 and 0<=args.port<=65535):
        parser.error("Недопустимый лимит")
    out=resolve_report_path(args.output)
    out.mkdir(parents=True,exist_ok=True)
    import fcntl
    with (out/"review.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if args.phase=="review":
            review(out,args.port)
            return
        report=dict(protocol=SCHEMA,source=REPO,phase=args.phase,status="incomplete",
                    training_ready=False,attribution_verified_per_source=False)
        try:
            if args.phase=="scan":
                scan(args,out,report)
            else:
                prepare(out,report)
        except (Exception,KeyboardInterrupt) as exc:
            report.update(status="blocked",error_type=type(exc).__name__)
            raise
        finally:
            # Не уничтожаем сводку решений при повторном scan/prepare.
            if (out/"decisions.LOCAL.json").exists():
                export_reviews(out,get(out/"panel.LOCAL.json"),get(out/"decisions.LOCAL.json")["decisions"])
            else:
                atomic(out/"share.json",report)
            print("Для передачи только:",out/"share.json",flush=True)


if __name__=="__main__":
    main()
