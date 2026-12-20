#!/usr/bin/env python3
"""YODAS 2.1: маленький парный аудит исходных границ на непрерывной речи."""
import argparse
import array
import sys
from collections import Counter, defaultdict
import json
import math
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tarfile
import tempfile
import wave

import course_stt_yodas_review as yd
from report_paths import ROOT, REPORTS, resolve_report_path

REPO = "espnet/yodas2.1"
SCHEMA = "yodas2-continuous-v1"
OUT = REPORTS / "stt-yodas2-continuous-v1"
RATE = yd.RATE
MIB = yd.MIB
MAX_MEMBER = 128 * MIB
MIN_MARGIN = .4
MAX_MARGIN = 1.2
FRAME = 512


def files_for(api, revision):
    result = []
    for part in yd.PARTS:
        files = {f.path: f.size for f in api.list_repo_tree(
            REPO, path_in_repo=f"data/{part}", recursive=True, repo_type="dataset", revision=revision)
            if isinstance(getattr(f, "size", None), int) and f.size > 0}
        for path, size in files.items():
            match = re.fullmatch(rf"data/{part}/text/(\d{{8}})\.json", path)
            if not match:
                continue
            base = f"data/{part}"
            audio = f"{base}/audio/{match[1]}.tar.gz"
            duration = f"{base}/duration/{match[1]}.txt"
            if audio in files and duration in files:
                result.append(dict(part=part, text=path, text_bytes=size, duration=duration,
                                   duration_bytes=files[duration], audio=audio, audio_bytes=files[audio]))
    return result


def download(out, revision, remote, expected):
    from huggingface_hub import hf_hub_download
    p = Path(hf_hub_download(REPO, remote, revision=revision, repo_type="dataset", token=False,
                             local_dir=out/"downloads"))
    if p.stat().st_size != expected:
        raise ValueError("Размер файла не совпал с закреплённым индексом")
    return p


def parse_metadata(raw_text, raw_duration, archive, priority):
    durations = {}
    for line in raw_duration.decode("utf-8-sig").splitlines():
        if not line.strip():
            continue
        p = line.split()
        if len(p) != 2 or not yd.ID_RE.fullmatch(p[0]) or p[0] in durations:
            raise ValueError("Неоднозначная строка duration")
        seconds = float(p[1])
        if not math.isfinite(seconds) or seconds <= 0:
            raise ValueError("Некорректная длительность видео")
        durations[p[0]] = seconds
    objects = json.loads(raw_text)
    if not isinstance(objects, list):
        raise ValueError("Неизвестный формат JSON YODAS2")
    rows, counts, seen_videos, seen_ids = [], Counter(), set(), set()
    for obj in objects:
        video = obj["audio_id"]
        labels = obj["text"]
        if not isinstance(video, str) or not yd.ID_RE.fullmatch(video) or video in seen_videos or not isinstance(labels, dict):
            raise ValueError("Неоднозначный объект audio_id/text")
        seen_videos.add(video)
        duration = durations.get(video)
        for uid, value in labels.items():
            counts["captions"] += 1
            if uid in seen_ids:
                raise ValueError("Повтор ID субтитров")
            seen_ids.add(uid)
            if yd.source_group(uid) != video or not isinstance(value, str):
                counts["bad_id_or_text"] += 1
                continue
            # Две последние части ID — сотые доли секунды по загрузчику YODAS2.
            start_cs, end_cs = map(int, uid.rsplit("-", 2)[-2:])
            start, end = start_cs/100, end_cs/100
            text = yd.clean_text(value)
            kind = yd.mixed_kind(text)
            if not kind:
                continue
            counts["mixed"] += 1
            if duration is None or not (.5 <= end-start <= 16 and start >= MIN_MARGIN
                                         and end+MIN_MARGIN <= duration):
                counts["invalid_or_no_margin"] += 1
                continue
            rank = priority.get(uid)
            prior = rank[0] if rank and rank[1] == text else None
            if rank and prior is None:
                counts["prior_text_mismatch"] += 1
            rows.append(dict(uid=uid, group=video, text=text, kind=kind, tutor=bool(yd.TUTOR.search(text)),
                             archive=archive, start_cs=start_cs, end_cs=end_cs, video_seconds=duration,
                             prior_index=prior))
            counts["matched_prior"] += prior is not None
            counts["candidates"] += 1
    return rows, counts


def prior_panel(path):
    panel = path/"panel.LOCAL.json"
    if not panel.is_file():
        return {}, [], None
    old = yd.get(panel)
    if old.get("schema") != yd.SCHEMA:
        raise ValueError("Неизвестная версия старой панели")
    first = old["rows"][:3]
    return {r["uid"]:(i,r["text"]) for i,r in enumerate(first)}, first, yd.file_sha(panel)


def choose_entry(entries, rows, audio_budget):
    by_archive = defaultdict(list)
    for row in rows:
        by_archive[row["archive"]].append(row)
    eligible = [e for e in entries if e["audio_bytes"] <= audio_budget and by_archive[e["audio"]]]
    if not eligible:
        return None
    def key(e):
        rs = by_archive[e["audio"]]
        prior = {r["prior_index"] for r in rs if r["prior_index"] is not None}
        groups = {r["group"] for r in rs}
        tutor = {r["group"] for r in rs if r["tutor"]}
        return (-len(prior), -min(len(tutor), 12), -min(len(groups), 24), e["audio_bytes"], e["audio"])
    return min(eligible, key=key)


def select(rows, limit):
    prior = sorted([r for r in rows if r["prior_index"] is not None], key=lambda r:r["prior_index"])
    picked = prior[:limit]
    texts = {r["text"].casefold() for r in picked}
    groups = Counter(r["group"] for r in picked)
    for r in yd.select_rows([r for r in rows if r["prior_index"] is None and r["text"].casefold() not in texts],
                            len(rows), per_group=2):
        if len(picked) >= limit:
            break
        if groups[r["group"]] >= 2:
            continue
        picked.append(r)
        groups[r["group"]] += 1
    return picked


def scan(args, out, report):
    from huggingface_hub import HfApi
    path = out/"scan.LOCAL.json"
    if path.exists():
        old = yd.get(path)
        if old.get("schema") != SCHEMA:
            raise ValueError("Другой протокол плана")
        report.update(old["summary"])
        print("План уже закреплён; для иных лимитов — новый --output", flush=True)
        return
    api = HfApi()
    info = api.dataset_info(REPO, token=False)
    revision = info.sha
    if not re.fullmatch(r"[a-f0-9]{40}", revision or ""):
        raise ValueError("Не удалось закрепить ревизию")
    card = info.card_data
    license_id = card.get("license") if isinstance(card,dict) else getattr(card,"license",None)
    if isinstance(license_id,list) and len(license_id)==1:
        license_id = license_id[0]
    if not license_id:
        from huggingface_hub import hf_hub_download
        readme=Path(hf_hub_download(REPO,"README.md",revision=revision,repo_type="dataset",
                                     token=False,local_dir=out/"downloads"))
        front=readme.read_text(encoding="utf-8-sig").split("---",2)
        if len(front)==3 and not front[0].strip():
            m=re.search(r"^license:\s*['\"]?(cc-by-[34]\.0)['\"]?\s*$",front[1],re.M)
            license_id=m[1] if m else None
    if license_id not in ("cc-by-4.0","cc-by-3.0"):
        raise ValueError("Лицензия карточки не подтверждена")
    old_out = resolve_report_path(args.prior)
    priority, first, old_sha = prior_panel(old_out)
    old_archives = {r["archive"] for r in first}
    entries = files_for(api, revision)
    if not entries:
        raise ValueError("Не найдены документированные тройки audio/text/duration RU")
    # Номера старых шардов только приоритет поиска; соответствие никогда не предполагаем.
    entries.sort(key=lambda e:(e["audio"] not in old_archives, yd.rank(e["audio"])))
    report.update(revision=revision, dataset_license=license_id, prior_requested=len(first),
                  indexed_archives=len(entries), audio_budget_mib=args.audio_mib)
    rows, scanned, counts, size = [], [], Counter(), 0
    for e in entries:
        if len(scanned) >= args.text_files:
            break
        need = e["text_bytes"]+e["duration_bytes"]
        if size+need > args.text_mib*MIB:
            continue
        rt = download(out, revision, e["text"], e["text_bytes"]).read_bytes()
        rd = download(out, revision, e["duration"], e["duration_bytes"]).read_bytes()
        candidates, stats = parse_metadata(rt,rd,e["audio"],priority)
        e.update(text_sha256=yd.digest(rt),duration_sha256=yd.digest(rd))
        rows.extend(candidates); scanned.append(e); counts.update(stats); size += need
        report.update(metadata_files=len(scanned), metadata_bytes=size, counts=dict(counts))
        print(f"Метаданные {len(scanned)}/{args.text_files}: mixed {counts['mixed']}, совпадений старых ID+текст {counts['matched_prior']}",flush=True)
        # Если все три найденные старые фразы в одном допустимом архиве, не ищем дальше.
        chosen = choose_entry(scanned,rows,args.audio_mib*MIB)
        if priority and chosen and {r["prior_index"] for r in rows if r["archive"]==chosen["audio"] and r["prior_index"] is not None} == set(range(len(first))):
            if sum(r["archive"]==chosen["audio"] for r in rows) >= args.limit:
                break
    entry = choose_entry(scanned,rows,args.audio_mib*MIB)
    selected = select([r for r in rows if entry and r["archive"]==entry["audio"]],args.limit*3)
    matched = sum(r["prior_index"] is not None for r in selected)
    # Даже 1 точная пара полезна для диагностики обрезки; без пары нужен разнообразный пилот.
    ready = bool(entry and (matched or (len(selected)>=min(6,args.limit) and len({r["group"] for r in selected})>=min(3,args.limit))))
    prior_shards={r["archive"] for r in rows if r["prior_index"] is not None}
    report.update(status="metadata_ready" if ready else "insufficient_candidates_in_budget",
                  prior_matches_in_scan=len({r["prior_index"] for r in rows if r["prior_index"] is not None}),
                  prior_shard_sizes_mib=sorted(round(e["audio_bytes"]/MIB,1) for e in scanned if e["audio"] in prior_shards),
                  planned_candidates=len(selected), planned_groups=len({r["group"] for r in selected}),
                  planned_prior_matches=matched, planned_audio_bytes=entry["audio_bytes"] if entry else 0,
                  review_target=args.limit)
    yd.atomic(path,dict(schema=SCHEMA,repo=REPO,revision=revision,dataset_license=license_id,
                       entry=entry,rows=selected,prior_path=str(old_out),prior_panel_sha256=old_sha,
                       target=args.limit,summary=dict(report)))
    print(f"{report['status']}: {len(selected)} кандидатов, старых пар {matched}/{len(first)}, аудио {report['planned_audio_bytes']/MIB:.1f} MiB. Аудио не скачивалось.",flush=True)


class Silero:
    """Только поддерживаемый stateful ONNX-контракт; сброс состояния на каждом окне."""
    def __init__(self, path):
        import numpy as np
        import onnxruntime as ort
        self.np = np
        options = ort.SessionOptions()
        options.intra_op_num_threads = options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(str(path),sess_options=options,providers=["CPUExecutionProvider"])
        inputs = {x.name:x for x in self.session.get_inputs()}
        if set(inputs)!={"input","state","sr"} or len(self.session.get_outputs())!=2:
            raise ValueError("Неподдерживаемый Silero ONNX; нужен вариант input/state/sr")
        self.sha = yd.file_sha(path)
        # Проверяем интерфейс до загрузки архива, а не после неё.
        self.probabilities(bytes(FRAME*2))

    def probabilities(self, pcm):
        np = self.np
        samples = np.frombuffer(pcm,dtype="<i2").astype(np.float32)/32768
        state = np.zeros((2,1,128),dtype=np.float32)
        context = np.zeros((1,64),dtype=np.float32)
        probs = []
        for i in range(0,len(samples)-FRAME+1,FRAME):
            block = np.concatenate((context,samples[i:i+FRAME][None,:]),axis=1)
            p,state = self.session.run(None,{"input":block,"state":state,"sr":np.array(RATE,dtype=np.int64)})
            value = float(np.asarray(p).item())
            if not math.isfinite(value) or not 0<=value<=1 or state.shape!=(2,1,128):
                raise ValueError("Неожиданный выход Silero")
            probs.append(value)
            context = block[:,-64:].copy()
        return probs


def bounds(n, start, end, probs=None):
    """Никогда не сужаем исходную метку. Ищем тихий край вне 400 мс."""
    margin = round(MIN_MARGIN*RATE)
    fixed = round(.5*RATE)
    if not (0 <= start < end <= n):
        raise ValueError("Метка вне декодированного окна")
    if probs is None:
        return max(0,start-fixed),min(n,end+fixed),"not_checked_by_vad"
    # 5 полных 32-мс окон тишины. VAD не гарантирует целостности слова.
    quiet_frames = 5
    def quiet(i):
        return 0<=i and i+quiet_frames<=len(probs) and all(p<.35 for p in probs[i:i+quiet_frames])
    left = next((i*FRAME for i in range((start-margin)//FRAME,-1,-1) if quiet(i) and (i+quiet_frames)*FRAME<=start),None)
    right = next(((i+quiet_frames)*FRAME for i in range(max(0,(end+margin+FRAME-1)//FRAME-quiet_frames),len(probs))
                  if quiet(i) and i*FRAME>=end and (i+quiet_frames)*FRAME>=end+margin),None)
    status = "quiet_edges_detected" if left is not None and right is not None else "speech_or_uncertain_edge"
    return left if left is not None else 0, right if right is not None else n,status


def decode_window(path,row):
    start,end=row["start_cs"]/100,row["end_cs"]/100
    left=max(0,start-MAX_MARGIN); right=min(row["video_seconds"],end+MAX_MARGIN)
    expected=round((right-left)*RATE)
    result=subprocess.run(["ffmpeg","-nostdin","-v","error","-xerror","-ss",f"{left:.4f}","-i",str(path),
                           "-vn","-map","0:a:0","-ac","1","-ar",str(RATE),"-t",f"{right-left:.4f}","-f","s16le","pipe:1"],
                          capture_output=True,check=True,timeout=60)
    pcm=result.stdout
    if len(pcm)%2 or abs(len(pcm)//2-expected)>round(.08*RATE):
        raise ValueError("Неполное окно из исходного видео")
    a,b=round((start-left)*RATE),round((end-left)*RATE)
    if a<round(MIN_MARGIN*RATE)-1 or b+round(MIN_MARGIN*RATE)>len(pcm)//2+1:
        raise ValueError("Недостаточно реального аудио вокруг исходной метки")
    return pcm,a,b,left


def write_wav(path,pcm):
    work=path.with_suffix(".tmp.wav")
    with wave.open(str(work),"wb") as w:
        w.setparams((1,2,RATE,0,"NONE","not compressed"))
        w.writeframes(pcm)
    work.replace(path)
    return yd.file_sha(path)


def make_clip(out,data,row,path,vad,previous):
    pcm,a,b,left=decode_window(path,row)
    lo,hi,status=bounds(len(pcm)//2,a,b,vad.probabilities(pcm) if vad else None)
    if not 0<=lo<=a<b<=hi<=len(pcm)//2:
        raise ValueError("Некорректные границы расширенного фрагмента")
    segment=pcm[lo*2:hi*2]
    samples=array.array("h")
    samples.frombytes(segment)
    if sys.byteorder!="little":samples.byteswap()
    if not samples or max(samples)-min(samples)<100:
        raise ValueError("Плоский сигнал")
    sid="yd2-"+yd.rank(row["uid"])[:24]
    wav=out/"audio"/(sid+".wav")
    comparison=out/"audio"/(sid+"-original.wav")
    orig_label="По исходной метке (YODAS 2.1)"
    if row["prior_index"] is not None:
        old=previous[row["prior_index"]]
        oldroot=Path(data["prior_path"])
        source=(oldroot/old["audio"]).resolve()
        if old["uid"]!=row["uid"] or old["text"]!=row["text"] or not source.is_relative_to(oldroot/"audio") or yd.file_sha(source)!=old["wav_sha256"]:
            raise ValueError("Старая пара не совпадает с закреплённым аудио")
        shutil.copyfile(source,comparison)
        orig_label="Старая нарезка (YODAS 1.1)"
    else:
        write_wav(comparison,pcm[a*2:b*2])
    return dict(row,id=sid,audio="audio/"+wav.name,wav_sha256=write_wav(wav,segment),
                pcm_sha256=yd.digest(segment),seconds=len(segment)/(2*RATE),
                comparison_audio="audio/"+comparison.name,comparison_sha256=yd.file_sha(comparison),comparison_label=orig_label,
                edge_status=status,margin_left_ms=round((a-lo)*1000/RATE),margin_right_ms=round((hi-b)*1000/RATE),
                actual_start=left+lo/RATE,actual_end=left+hi/RATE,source=REPO,revision=data["revision"],
                dataset_license=data["dataset_license"],source_text_file=data["entry"]["text"],
                source_text_sha256=data["entry"]["text_sha256"],source_duration_sha256=data["entry"]["duration_sha256"],
                source_group_kind="opaque_video_not_speaker",
                label_kind="caption_unverified_extended",attribution_status="not_verified_per_source")


def resolve_vad(args):
    if args.without_vad:
        return None
    paths=[args.vad_model] if args.vad_model else [ROOT/"resources/models/silero_vad.onnx",ROOT.parent/"ai-tutor-voice/resources/models/silero_vad.onnx"]
    for path in paths:
        if path and path.is_file():
            return Silero(path)
    raise ValueError("Не найден локальный Silero VAD. Укажи --vad-model /путь/к/silero_vad.onnx или явно --without-vad для ручной проверки с фиксированным запасом.")


def prepare(args,out,report):
    scanfile=out/"scan.LOCAL.json"
    data=yd.get(scanfile)
    report.update(data["summary"])
    report["phase"]="prepare"
    if data["schema"]!=SCHEMA or data["repo"]!=REPO or data["summary"]["status"]!="metadata_ready":
        raise ValueError("Нет пригодного плана scan")
    panel=out/"panel.LOCAL.json"
    fingerprint=yd.file_sha(scanfile)
    if panel.exists():
        old=yd.get(panel)
        if old["schema"]!=SCHEMA or old["scan_sha256"]!=fingerprint:
            raise ValueError("Панель не совпадает с планом")
        report.update(old["summary"])
        return
    _,previous,prior_sha=prior_panel(Path(data["prior_path"]))
    if data["prior_panel_sha256"]!=prior_sha and any(r["prior_index"] is not None for r in data["rows"]):
        raise ValueError("Старая панель изменилась после scan")
    vad=resolve_vad(args)
    report.update(vad_used=vad is not None,vad_sha256=vad.sha if vad else None)
    print("Silero: "+("проверка границ, без сужения исходной метки" if vad else "выключен явно, ручная проверка, реальный запас 500 мс"),flush=True)
    entry=data["entry"]
    if entry["audio_bytes"]>data["summary"]["audio_budget_mib"]*MIB:
        raise ValueError("Архив превышает закреплённый бюджет")
    print(f"Подготовка одного архива: {entry['audio_bytes']/MIB:.1f} MiB",flush=True)
    path=download(out,data["revision"],entry["audio"],entry["audio_bytes"])
    (out/"audio").mkdir(exist_ok=True)
    targets=defaultdict(list)
    for row in data["rows"]:
        targets[row["group"]].append(row)
    rows,seen,rejected=[],set(),Counter()
    with tarfile.open(path,"r|gz") as tar:
        for member in tar:
            src=PurePosixPath(member.name)
            video=src.stem
            if video not in targets or not member.isfile():
                continue
            if video in seen:
                rows=[r for r in rows if r["group"]!=video]
                rejected["duplicate_video_member"]+=len(targets[video]);continue
            seen.add(video)
            if not 0<member.size<=MAX_MEMBER:
                rejected["member_size"]+=len(targets[video]);continue
            f=tar.extractfile(member)
            if f is None:
                rejected["missing_member"]+=len(targets[video]);continue
            # Один seekable временный файл на видео, не распаковываем весь архив.
            with tempfile.NamedTemporaryFile(suffix=src.suffix[:12],dir=out) as tmp:
                shutil.copyfileobj(f,tmp);tmp.flush()
                if tmp.tell()!=member.size:
                    rejected["incomplete_member"]+=len(targets[video]);continue
                for row in targets[video]:
                    try:
                        rows.append(make_clip(out,data,row,Path(tmp.name),vad,previous))
                    except (subprocess.CalledProcessError,subprocess.TimeoutExpired):
                        rejected["decode_error"]+=1
                    except ValueError as exc:
                        rejected[str(exc)]+=1
            report.update(decoded=len(rows),audio_rejected=dict(rejected))
            print(f"Видео {len(seen)}/{len(targets)}: {len(rows)} клипов",flush=True)
    rejected["missing_video"]+=sum(len(targets[v]) for v in set(targets)-seen)
    unique={}
    for row in sorted(rows,key=lambda r:(r["prior_index"] is None,r["prior_index"] if r["prior_index"] is not None else 999,yd.rank(r["uid"]))):
        unique.setdefault(row["pcm_sha256"],row)
    final=select(list(unique.values()),data["target"])
    report.update(status="review_ready" if final else "no_reviewable_audio",review_count=len(final),
                  review_video_groups=len({r["group"] for r in final}),review_prior_pairs=sum(r["prior_index"] is not None for r in final),
                  edge_status=dict(Counter(r["edge_status"] for r in final)),audio_rejected=dict(rejected),
                  duplicate_pcm=len(rows)-len(unique))
    if final:
        yd.atomic(panel,dict(schema=SCHEMA,scan_sha256=fingerprint,rows=final,summary=dict(report)))
    print(f"К проверке: {len(final)}; прежних пар {report['review_prior_pairs']}; границы {report['edge_status']}",flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase",choices=("scan","prepare","review"))
    parser.add_argument("--output",type=Path,default=OUT)
    parser.add_argument("--prior",type=Path,default=yd.OUT)
    parser.add_argument("--text-files",type=int,default=32)
    parser.add_argument("--text-mib",type=int,default=64)
    parser.add_argument("--audio-mib",type=int,default=2048)
    parser.add_argument("--limit",type=int,default=12)
    parser.add_argument("--port",type=int,default=0)
    vad=parser.add_mutually_exclusive_group()
    vad.add_argument("--vad-model",type=Path)
    vad.add_argument("--without-vad",action="store_true")
    args=parser.parse_args()
    if not (1<=args.limit<=120 and 1<=args.text_files<=200 and 1<=args.text_mib<=256 and 1<=args.audio_mib<=8192 and 0<=args.port<=65535):
        parser.error("Недопустимый лимит")
    out=resolve_report_path(args.output)
    if out==resolve_report_path(args.prior):
        parser.error("Нельзя перезаписывать старую панель")
    out.mkdir(parents=True,exist_ok=True)
    import fcntl
    with (out/"review.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if args.phase=="review":
            yd.review(out,args.port,schema=SCHEMA)
            return
        report=dict(protocol=SCHEMA,source=REPO,phase=args.phase,status="incomplete",training_ready=False,attribution_verified_per_source=False)
        try:
            if args.phase=="scan":scan(args,out,report)
            else:prepare(args,out,report)
        except (Exception,KeyboardInterrupt) as exc:
            report.update(status="blocked",error_type=type(exc).__name__)
            raise
        finally:
            if (out/"decisions.LOCAL.json").exists():
                yd.export_reviews(out,yd.get(out/"panel.LOCAL.json"),yd.get(out/"decisions.LOCAL.json")["decisions"])
            else:yd.atomic(out/"share.json",report)
            print("Для передачи только:",out/"share.json",flush=True)


if __name__=="__main__":
    main()
