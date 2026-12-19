"""Независимый срез короткой человеческой речи Tatoeba, одна Qwen.

Не train и не подбор параметров; уровень диктора только самооценка.
Аудио, имена авторов, лицензии и дословные результаты остаются на Mac.
"""
import argparse
import bz2
from collections import Counter, defaultdict, deque
import csv
import hashlib
import io
import os
from pathlib import Path
import shutil
from statistics import median
import subprocess
import tarfile
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import wave

from course_qwen_mask_audit import tokens, distance
from course_qwen_runtime import QwenSTT, REVISION, VERSIONS, RATE
from course_stt_data_inventory import FILES, allowed_license, audio_index, fetch, classify
from course_stt_quality import atomic, get, file_sha
from course_stt_edge_silence import confusion
from report_paths import REPORTS, resolve_report_path

DEFAULT_OUT = REPORTS / "stt-human-reference-v1"
EXPORTS = dict(FILES, skills="user_languages.tar.bz2")
QUOTAS = {
    "en_native_level/am_i": 12,
    "en_native_level/i_am": 10,
    "en_native_level/im": 8,
    "en_native_level/can_i": 8,
    "en_native_level/short": 10,
    "en_native_level/other_question": 8,
    "en_ru_native_level_learner/contrast": 8,
    "ru_native_level/short": 10,
}
MAX_PER_SPEAKER = 6  # по всей панели, не по одному срезу
MAX_PER_TEXT = 2
MAX_AUDIO_BYTES = 2 * 1024 * 1024


def read_skills(path):
    """Формат официального экспорта: язык, уровень, username, описание.
    Уровень 5 = Native level, а не проверенное происхождение диктора.
    Описание может содержать экранированные переводы строк и табуляции.
    Оно не используется для классификации и не трактуется как новая запись.
    """
    profiles = defaultdict(dict)
    stats = Counter()
    with tarfile.open(path, "r:bz2") as archive:
        members = [m for m in archive if m.isfile() and m.name.endswith((".csv", ".tsv"))]
        if len(members) != 1 or members[0].size > 100 * 1024 * 1024:
            raise ValueError("Неожиданный формат user_languages")
        with archive.extractfile(members[0]) as raw:
            start = None
            # MySQL TSV: нечётное число обратных слешей перед LF означает
            # продолжение поля; чётное — экранированный литеральный слеш.
            # Читаем только по LF, чтобы CR внутри описания не разрывал запись.
            for line in io.TextIOWrapper(raw, encoding="utf-8-sig", newline="\n"):
                body = line.rstrip("\r\n")
                if start is None:
                    start = body
                else:
                    stats["continuation_lines"] += 1
                slashes = len(body) - len(body.rstrip("\\"))
                if line.endswith("\n") and slashes % 2:
                    continue
                fields = start.split("\t", 3)
                start = None
                stats["logical_rows"] += 1
                if len(fields) < 3:
                    stats["malformed_rows"] += 1
                    continue
                # Последнее необязательное поле может быть пустым/отсутствовать.
                lang, level, username = fields[:3]
                if lang not in ("eng", "rus") or not username or username == "\\N":
                    continue
                # Не пытаться присвоить уровень по испорченному имени.
                if "\\" in username or any(c.isspace() for c in username):
                    stats["invalid_target_username"] += 1
                    continue
                if level not in tuple(str(i) for i in range(6)):
                    # Неизвестный/пустой уровень не даёт права считать носителем.
                    stats["unknown_target_level"] += 1
                    continue
                u = username.casefold()
                value = int(level)
                # Конфликтующие декларации исключаем, не выбираем максимальную.
                prev = profiles[u].get(lang, value)
                profiles[u][lang] = value if prev == value else None
                stats["valid_target_rows"] += 1
            if start is not None:
                # Архив закончился посреди экранированного описания.
                stats["incomplete_records"] += 1
    stats["target_accounts"] = len(profiles)
    for lang in ("eng", "rus"):
        stats[f"{lang}_native_level_accounts"] = sum(p.get(lang) == 5 for p in profiles.values())
    return profiles, dict(stats)


def classify_group(text, lang, levels):
    info = classify(text, lang)
    if info is None or info[0] == "mixed_script_candidate":
        return None
    words = tokens(text)
    if not 1 <= len(words) <= 6:
        return None
    if lang == "rus":
        return "ru_native_level/short" if levels.get("rus") == 5 and len(words)<=4 else None
    pair = tuple(words[:2])
    if pair == ("am", "i") and text.rstrip().endswith("?"):
        kind = "am_i"
    elif pair == ("i", "am"):
        kind = "i_am"
    elif words[0] == "i'm":
        kind = "im"
    elif pair == ("can", "i") and text.rstrip().endswith("?"):
        kind = "can_i"
    elif len(words) <= 2:
        kind = "short"
    elif text.rstrip().endswith("?") and len(words)<=5:
        kind = "other_question"
    else:
        return None
    if levels.get("eng") == 5:
        return "en_native_level/" + kind
    en = levels.get("eng")
    if levels.get("rus") == 5 and en in (1,2,3) and kind in ("am_i","i_am","im","can_i","short"):
        return "en_ru_native_level_learner/contrast"
    return None


def stable(value):
    return hashlib.sha256(("stt-human-reference-v1|" + str(value)).encode()).hexdigest()


def select(candidates):
    """Детерминированный round-robin по авторам, без гипотез ASR.
    Ограничения на аудио ID, автора и нормализованный текст действуют глобально.
    """
    used, speakers, texts = set(), Counter(), Counter()
    selected, coverage = [], {}
    for group, quota in QUOTAS.items():
        by_speaker = defaultdict(deque)
        dedup = set()
        for row in sorted(candidates.get(group, ()), key=lambda r: stable(r["audio_id"])):
            key = row["audio_author"].casefold()
            norm = " ".join(tokens(row["text"]))
            pair=(key,norm)
            if pair in dedup:
                continue
            dedup.add(pair)
            by_speaker[key].append(row)
        counts = Counter()
        n = 0
        # Каждый раунд не более одного клипа от автора, редко доступные группы первыми.
        while n < quota:
            progress = False
            for key in sorted(by_speaker,key=lambda k:(speakers[k],counts[k],stable(k))):
                if speakers[key] >= MAX_PER_SPEAKER or n >= quota:
                    continue
                while by_speaker[key]:
                    row = by_speaker[key].popleft()
                    norm = (row["language"]," ".join(tokens(row["text"])))
                    if row["audio_id"] in used or texts[norm]>=MAX_PER_TEXT:
                        continue
                    selected.append(dict(row, group=group))
                    used.add(row["audio_id"]); speakers[key]+=1; texts[norm]+=1; counts[key]+=1
                    n+=1; progress=True
                    break
            if not progress:
                break
        coverage[group] = dict(quota=quota, selected=n, speaker_groups=len(counts),
                               eligible_speaker_groups=len(by_speaker),
                               eligible_distinct_speaker_text_pairs=len(dedup))
    return selected, coverage


def collect(paths):
    profiles, skills_metadata = read_skills(paths["skills"])
    print("Языковые уровни:", skills_metadata, flush=True)
    if not profiles:
        raise ValueError("В user_languages нет читаемых уровней EN/RU; проверь формат экспорта")
    audio, licensing = audio_index(paths["audio"])
    candidates = defaultdict(list)
    for lang in ("eng", "rus"):
        with bz2.open(paths[lang], "rt", encoding="utf-8-sig", newline="") as file:
            for row in csv.reader(file, delimiter="\t", quoting=csv.QUOTE_NONE):
                if len(row) != 6:
                    raise ValueError("Неожиданный формат таблицы предложений")
                sid, language, text, author, _, _ = row
                if language != lang or sid not in audio or not author or author == "\\N":
                    continue
                # Сначала отмести неподходящую длину и письменность.
                if classify(text,lang) is None:
                    continue
                for aid, speaker, license_, attribution in audio[sid]:
                    levels = profiles.get(speaker.casefold(),{})
                    group = classify_group(text,lang,levels)
                    if group is None:
                        continue
                    candidates[group].append(dict(sentence_id=sid,audio_id=aid,
                        language=lang,text=text,text_author=author,
                        text_license="CC-BY-2.0-FR",audio_author=speaker,
                        audio_license=license_,audio_attribution_url=attribution,
                        speaker_self_report=dict(eng=levels.get("eng"),rus=levels.get("rus")),
                        audio_url=f"https://tatoeba.org/audio/download/{aid}"))
    rows, coverage = select(candidates)
    return rows, coverage, licensing, skills_metadata


def manifest_for(out):
    manifest = out/"manifest.LOCAL.json"
    if manifest.exists():
        data=get(manifest)
        if data.get("schema")!="tatoeba-human-reference-v1":
            raise ValueError("Несовместимый манифест")
        if (out/"share.json").exists() and get(out/"share.json").get("manifest_sha256")!=file_sha(manifest):
            raise ValueError("Манифест изменился; укажи новый --output")
        return data
    cache=out/"metadata"
    cache.mkdir(exist_ok=True)
    # Если инвентаризация уже скачала индексы, используем те же файлы,
    # не модифицируя её отчёт. Недостающий user_languages загружается отдельно.
    prior=REPORTS/"stt-data-inventory-v1"/"metadata"
    paths,sources={},{}
    for key in EXPORTS:
        name=Path(EXPORTS[key]).name
        if not (cache/name).exists() and (prior/name).is_file():
            shutil.copyfile(prior/name,cache/name)
        paths[key],sources[key]=fetch(cache,key,files=EXPORTS)
    rows,coverage,licensing,skills_metadata=collect(paths)
    data=dict(schema="tatoeba-human-reference-v1",sources=sources,
              licensing=licensing,skills_metadata=skills_metadata,coverage=coverage,rows=rows)
    atomic(manifest,data)
    return data


def validated_audio_id(row):
    aid=row["audio_id"]
    if (not isinstance(aid,str) or not aid.isascii() or not aid.isdecimal()
            or row["audio_url"]!=f"https://tatoeba.org/audio/download/{aid}"
            or not allowed_license(row["audio_license"])):
        raise ValueError("Недопустимый ID или лицензия")
    return aid


def download_audio(row, folder):
    aid=validated_audio_id(row)
    raw=folder/(aid+".audio")
    if not raw.exists():
        tmp=raw.with_suffix(".part")
        headers={"User-Agent":"AI-Tutor-research/1.0"}
        try:
            with urlopen(Request(row["audio_url"],headers=headers),timeout=30) as resp, tmp.open("wb") as file:
                total=0
                while chunk:=resp.read(65536):
                    total+=len(chunk)
                    if total>MAX_AUDIO_BYTES:
                        raise ValueError("Неожиданно большой аудиофайл")
                    file.write(chunk)
            if not total:
                raise ValueError("Пустой аудиофайл")
            tmp.replace(raw)
        finally:
            tmp.unlink(missing_ok=True)
        time.sleep(.4)
    return raw


def wav_pcm(path):
    import numpy as np
    with wave.open(str(path),"rb") as wav:
        if (wav.getnchannels(),wav.getsampwidth(),wav.getframerate())!=(1,2,RATE):
            raise ValueError("Некорректный WAV")
        n=wav.getnframes()
        if not RATE//10 <= n <= RATE*12:
            raise ValueError("За пределами длительности 0,1–12 с")
        raw=wav.readframes(n)
    if len(raw)!=n*2:
        raise ValueError("Неполный PCM")
    return np.frombuffer(raw,dtype="<i2").astype(np.float32)/32768.,hashlib.sha256(raw).hexdigest()


def prepare_audio(rows, out, on_progress):
    folder=out/"audio"
    folder.mkdir(exist_ok=True)
    index=out/"audio.LOCAL.json"
    prepared=get(index) if index.exists() else {}
    inputs=[];failures=Counter()
    for i,row in enumerate(rows):
        aid=validated_audio_id(row)
        # 404/410 означают недоступный клип; остальные сетевые ошибки
        # прерывают прогон с сохранённым кэшем, чтобы не спамить сервер.
        try:
            raw=download_audio(row,folder) if aid not in prepared else folder/(aid+".audio")
        except HTTPError as exc:
            if exc.code not in (404,410):raise
            failures[row["group"]]+=1
            on_progress(len(inputs),dict(failures))
            print(f"Аудио {i+1}/{len(rows)} недоступно (HTTP {exc.code})",flush=True)
            continue
        except ValueError:
            failures[row["group"]]+=1
            on_progress(len(inputs),dict(failures))
            print(f"Аудио {i+1}/{len(rows)} исключено: размер",flush=True)
            continue
        wav=folder/(aid+".wav")
        if aid in prepared:
            previous=prepared[aid]
            if file_sha(raw)!=previous["raw_sha256"]:
                raise ValueError("Изменился исходный аудиофайл")
        else:
            tmp=folder/(aid+".part.wav")
            try:
                # 12.1 с — ограничитель декодирования; всё >12 с исключается,
                # поэтому частичные длинные записи не принимаются в оценку.
                subprocess.run(["ffmpeg","-v","error","-nostdin","-y","-protocol_whitelist","file,pipe","-i",str(raw),
                    "-t","12.1","-vn","-ac","1","-ar",str(RATE),"-c:a","pcm_s16le",str(tmp)],
                    check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                pcm,digest=wav_pcm(tmp)
                tmp.replace(wav)
                prepared[aid]=dict(raw_sha256=file_sha(raw),pcm_sha256=digest,seconds=len(pcm)/RATE)
                atomic(index,prepared)
            except (subprocess.CalledProcessError, ValueError,wave.Error,EOFError):
                failures[row["group"]]+=1
                tmp.unlink(missing_ok=True)
                on_progress(len(inputs),dict(failures))
                print(f"Аудио {i+1}/{len(rows)} исключено: формат/длительность",flush=True)
                continue
        pcm,digest=wav_pcm(wav)
        if digest!=prepared[aid]["pcm_sha256"]:
            raise ValueError("Изменился PCM")
        inputs.append((row,pcm))
        on_progress(len(inputs),dict(failures))
        print(f"Подготовлено аудио {i+1}/{len(rows)}",flush=True)
    return inputs,dict(failures)


def summary(rows):
    groups=defaultdict(list)
    for r in rows:
        groups[r["group"]].append(r)
    result={}
    for group, rr in groups.items():
        words=sum(r["words"] for r in rr)
        edits=sum(r["edits"] for r in rr)
        prefix=[r for r in rr if r["prefix_ok"] is not None]
        result[group]=dict(count=len(rr),exact=sum(r["exact"] for r in rr),words=words,edits=edits,
            wer_pct=round(100*edits/words,2) if words else None,
            prefix_total=len(prefix),prefix_ok=sum(r["prefix_ok"] for r in prefix),
            empty=sum(r["empty"] for r in rr),
            error_kinds=dict(Counter(r["error_kind"] for r in rr)),
            model_ms_median=median(r["latency_ms"] for r in rr))
    return result


def run(out):
    os.umask(0o077)
    if not shutil.which("ffmpeg"):
        raise ValueError("Нужен ffmpeg, используемый при подготовке CV6")
    out.mkdir(parents=True,exist_ok=True)
    data=manifest_for(out)
    public=[];private=[];failed={};total=None; actual_accounts=defaultdict(set)
    def save(complete):
        atomic(out/"transcripts.LOCAL.json",private)
        atomic(out/"share.json",dict(protocol=data["schema"],complete=complete,
            model_revision=REVISION,versions=VERSIONS,mask=os.environ.get("AI_TUTOR_QWEN_MASK","1"),
            manifest_sha256=file_sha(out/"manifest.LOCAL.json"),sources=data["sources"],
            coverage=data["coverage"],skills_metadata=data.get("skills_metadata"),
            audio_prepare_failures=failed,selected=len(data["rows"]),
            prepared=total,processed=len(public),metrics=summary(public),rows=public,
            evaluated_account_groups={k:len(v) for k,v in actual_accounts.items()},
            native_verified=False,reference_type="read_sentence_prompt",
            limits=["Native level — самооценка автора аудиозаписи, не подтверждение родного языка.",
                    "Текст предложения — опубликованный эталон чтения, не ручная проверка каждого PCM.",
                    "Независимость групп от прошлых корпусов не гарантирована; нет допуска в продукт.",
                    "Не обучать модель на этой панели и не подбирать по ней параметры."]))
    save(False)
    def progress(n,errors):
        nonlocal total,failed
        total=n;failed=errors;save(False)
    inputs,failed=prepare_audio(data["rows"],out,progress)
    total=len(inputs)
    save(False)
    if not total:
        print("Нет читаемых аудиозаписей; покрытие:",out/"share.json",flush=True)
        return
    backend=QwenSTT()
    try:
        backend.start()
        for i,(r,pcm) in enumerate(inputs):
            t=time.perf_counter()
            result=backend.recognize(pcm,None)
            latency=round((time.perf_counter()-t)*1000)
            hyp=result.text if result else ""
            a,b=tokens(r["text"]),tokens(hyp)
            prefix_len=2 if tuple(a[:2]) in (("am","i"),("i","am"),("can","i")) else 1 if a[:1]==["i'm"] else 0
            prefix_ok=(a[:prefix_len]==b[:prefix_len]) if prefix_len else None
            row=dict(case=i+1,group=r["group"],exact=a==b,words=len(a),edits=distance(a,b),
                prefix_ok=prefix_ok,error_kind=confusion(r["text"],hyp),empty=not bool(b),
                status=getattr(backend,"last_decode_status","unrecognized"),latency_ms=latency,
                seconds=len(pcm)/RATE)
            public.append(row)
            actual_accounts[r["group"]].add(r["audio_author"].casefold())
            private.append(dict(case=i+1,audio_id=r["audio_id"],group=r["group"],reference=r["text"],hypothesis=hyp,
                                exact=row["exact"],prefix_ok=prefix_ok))
            save(False)
            print(f"Qwen {i+1}/{total}",flush=True)
        save(True)
    finally:
        backend.close()
    print("Для передачи только:",out/"share.json",flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=DEFAULT_OUT)
    a=parser.parse_args()
    run(resolve_report_path(a.output))


if __name__=="__main__":
    main()
