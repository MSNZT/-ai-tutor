#!/usr/bin/env python3
"""Некомерческий пилот Qwen: SwitchLingua только train, внешний CS-FLEURS и старые контроли."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import hashlib
import html
import json
import math
from pathlib import Path, PurePosixPath
import re
import unicodedata

import course_stt_switchlingua_inventory as inv
import course_stt_codeswitch_training as cs
import course_stt_human_cs_replay as human
import course_stt_whisper_human as protection
from course_stt_quality import atomic, get, file_sha, production_pcm, score, scripts, tokens
from course_stt_codeswitch import PLAN, score as mixed_score
from course_qwen_smoke import read_audio
from report_paths import REPORTS, resolve_report_path

ft, pilot, audit = cs.ft, cs.pilot, cs.audit
OUT = REPORTS / "stt-switchlingua-adapter-v1"
REV = "004d29c4285ff505dfef251dc52293b32935e757"
CSV_SHA = "e9d3a7465ab4f265f3ca5e776251fb227d81ca93d5a9c9a7c15af357f8fd60c8"
INDEX_SHA = "1328d577adc1f8ad60ef3c7abe1da6334b40e75dac18d5c3e6702da7db6c74d8"
MIN_MIXED = 100
MAX_SECONDS = 12
DEV_COUNT = 48
TEST_MIN = 80
SEED = "switchlingua-ru-en-lora-20261220-v1"


def rank(value):
    return hashlib.sha256((SEED + str(value)).encode()).hexdigest()


def key(text):
    return tuple(tokens(text))


def text_label(text):
    text = unicodedata.normalize("NFC", " ".join(re.sub(r"\*\*([^*]+)\*\*", r"\1", text).split()))
    if (not text or len(text) > 240 or scripts(text) != {"LATIN", "CYRILLIC"}
            or not cs.supported_course_script(text)
            or any(c in text for c in "<>[]*\x00{}\\")
            or not all(scripts(w) in ({"LATIN"}, {"CYRILLIC"}, set()) for w in tokens(text))):
        return ""
    return text


def matrix_language(text):
    counts = Counter("ru" if scripts(w) == {"CYRILLIC"} else "en"
                     for w in tokens(text) if scripts(w) in ({"LATIN"}, {"CYRILLIC"}))
    return "en" if counts["en"] > counts["ru"] else "ru"


def exact_rows(header, rows, index):
    required = {"file_name", "text", "first_language", "second_language"}
    if not required <= set(header):
        raise ValueError("CSV не соответствует проверенной схеме file_name/text/first_language/second_language")
    by_path = {r["path"]: r for r in index}
    if len(by_path) != len(index):
        raise ValueError("Повтор пути в индексе")
    by_base = defaultdict(list)
    by_pair = Counter((r["context"], r["turn"]) for r in index)
    for r in index:
        by_base[PurePosixPath(r["path"]).name].append(r["path"])
    selected, skipped, seen = [], Counter(), set()
    for values in rows:
        meta = dict(zip(header, values))
        name = meta["file_name"].strip()
        p = PurePosixPath(name)
        if p.is_absolute() or ".." in p.parts:
            raise ValueError("Некорректный file_name")
        matches = [name] if name in by_path else by_base[name] if len(p.parts) == 1 else []
        if len(matches) != 1:
            raise ValueError("Неоднозначное соответствие file_name в CSV и индексе")
        path = matches[0]
        if path in seen:
            raise ValueError("Повтор записи в CSV")
        seen.add(path)
        # Не подменяем реального диктора сгенерированным профилем.
        if (meta["first_language"].strip().casefold() not in ("russian", "ru", "rus", "русский")
                or meta["second_language"].strip().casefold() not in ("english", "en", "eng", "английский")):
            raise ValueError("Не подтверждена пара Russian/English")
        info = by_path[path]
        pair = info["context"], info["turn"]
        if None in pair or by_pair[pair] != 1:
            skipped["ambiguous_turn"] += 1
            continue
        text = text_label(meta["text"])
        if not text:
            skipped["not_usable_mixed_text"] += 1
            continue
        selected.append(dict(remote=path, text=text, group=str(pair[0]), turn=pair[1],
                             language="mixed", matrix_language=matrix_language(text), split="train",
                             source=inv.REPO, revision=REV, license=inv.LICENSE,
                             label_kind="read_script_unverified", speaker=None))
    return selected, skipped


def source_data(folder):
    report = get(folder/"share.json")
    raw = (folder/"Russian.LOCAL.csv").read_bytes()
    index = get(folder/"audio-index.LOCAL.json")
    if (report["protocol"] != inv.SCHEMA or report["revision"] != REV
            or index["revision"] != REV or report["metadata_sha256"] != CSV_SHA
            or report["audio_index_sha256"] != INDEX_SHA or ft.sha(raw) != CSV_SHA
            or ft.sha(json.dumps(index["files"], ensure_ascii=False, sort_keys=True).encode()) != INDEX_SHA):
        raise ValueError("Инвентаризация не совпадает с проверенным отчётом")
    head, rows, _ = inv.read_csv(raw)
    return exact_rows(head, rows, index["files"])


def split_external(rows):
    # Один и тот же нормализованный текст никогда не попадает в обе части.
    # ID реального диктора нет; это внешний корпус, не speaker-disjoint holdout.
    groups = defaultdict(list)
    for r in rows:
        groups[key(r["text"])].append(r)
    dev, test = [], []
    for group in sorted(groups, key=lambda g: rank(" ".join(g))):
        if len(dev) < DEV_COUNT:
            dev.extend(groups[group])
        else:
            test.extend(groups[group])
    if len(dev) < DEV_COUNT or len(test) < TEST_MIN:
        raise ValueError("Не хватает внешней панели 48/80")
    return dev, test


def pcm_hash(x):
    import numpy as np
    return ft.sha(np.clip(np.rint(x * 32768), -32768, 32767).astype("<i2").tobytes())


def blocked_data(old, external, control):
    texts = {key(r["reference"]) for r in old if r["reference"]}
    texts.update(key(r["text"]) for r in external)
    texts.update(key(ref) for _, _, ref, _ in PLAN if ref)
    hashes = {pcm_hash(read_audio(Path(r["path"]), r["sha256"])) for r in old}
    hashes.update(r["sha256"] for r in external)
    for j in control:
        if j["ref"]["reference"]:
            texts.add(key(j["ref"]["reference"]))
        if j["pcm"] is not None:
            hashes.add(pcm_hash(j["pcm"]))
    return texts, hashes


def materialize(row, audio):
    from huggingface_hub import hf_hub_download
    import numpy as np
    payload = Path(hf_hub_download(inv.REPO, row["remote"], repo_type="dataset",
                                  revision=REV, token=True)).read_bytes()
    pcm = ft.encode_pcm(payload, MAX_SECONDS)
    seconds = len(pcm)/(2*ft.RATE)
    # Не обрезаем длинные реплики: ffmpeg декодирует с запасом, затем исключаем.
    if len(pcm) % 2 or not .5 <= seconds <= MAX_SECONDS:
        return None, "duration"
    samples = np.frombuffer(pcm, dtype="<i2").astype(np.int32)
    if np.ptp(samples) < 100:
        return None, "flat"
    uid = "sl-" + rank(row["remote"])[:24]
    dst = audio/(uid+".wav")
    ft.pcm_wave(dst, pcm)
    return dict(row, id=uid, audio=str(dst), sha256=ft.sha(pcm), seconds=seconds), None


def select_mono(rows, count, excluded, blocked):
    by_lang = defaultdict(list)
    for r in sorted(rows, key=lambda x: rank(x["id"])):
        lang = r["language"]
        if (r["split"] != "train" or (r["source"], lang) not in
                {("google/fleurs", "ru"), ("common_voice_spontaneous_6.0", "en")}
                or r["sha256"] in blocked or key(r["text"]) in excluded):
            continue
        if not key(r["text"]):
            continue
        read_audio(Path(r["audio"]), r["sha256"])
        by_lang[lang].append(r)
        excluded.add(key(r["text"]))
        blocked.add(r["sha256"])
    n = min(count//2, 128, len(by_lang["en"]), len(by_lang["ru"]))
    if n < max(32, count//4):
        raise ValueError("Недостаточный защитный моноязычный replay EN/RU")
    return by_lang["en"][:n] + by_lang["ru"][:n]


def preview(out, rows):
    # 12 клипов для быстрой проверки на слух, не отдельный тест модели.
    mixed = [r for r in rows if r["language"] == "mixed"]
    short = lambda r: sum(scripts(w) == {"LATIN"} for w in tokens(r["text"])) <= 2
    chosen = []
    for small in (True, False):
        group = [r for r in mixed if short(r) == small]
        chosen.extend(sorted(group, key=lambda r: rank(r["id"]))[:6])
    if len(chosen)<12:
        chosen.extend(r for r in sorted(mixed,key=lambda x:rank(x["id"])) if r not in chosen)
    chosen = chosen[:12]
    body = []
    for r in chosen:
        path = Path(r["audio"]).relative_to(out).as_posix()
        body.append(f'<section><p>{html.escape(r["id"])} · {r["seconds"]:.1f} с</p>'
                    f'<p>{html.escape(r["text"])}</p><audio controls preload="none" src="{html.escape(path, quote=True)}"></audio></section>')
    (out/"review.LOCAL.html").write_text(
        '<!doctype html><meta charset="utf-8"><title>SwitchLingua — локальный аудит</title>'
        '<style>body{font:18px system-ui;max-width:850px;margin:32px auto;padding:0 16px}section{border-bottom:1px solid #ccc;padding:12px}</style>'
        '<h1>Проверка соответствия звука сценарию</h1><p>Если слова отличаются существенно, не начинай обучение. Это выборочная проверка, не подтверждение всех текстов.</p>'
        + "".join(body), encoding="utf-8")


def fingerprint(args, control_identity, external_sha):
    return dict(revision=REV, csv=CSV_SHA, index=INDEX_SHA, model=ft.REVISION,
                external=external_sha, mono=file_sha(args.mono_panel), controls=control_identity,
                epochs=cs.EPOCHS, lr=cs.LR, seed=SEED, code={
                    p.name:file_sha(p) for p in (Path(__file__),Path(ft.__file__),Path(cs.__file__),
                                                Path(pilot.__file__),Path(audit.__file__))})


def prepare(args, out, excluded, blocked):
    selected, skipped = source_data(args.inventory)
    used_texts, used_pcm = set(excluded), set(blocked)
    filtered = []
    for r in sorted(selected, key=lambda x:rank(x["remote"])):
        k = key(r["text"])
        if k in used_texts:
            skipped["duplicate_or_control_text"] += 1
            continue
        used_texts.add(k)
        filtered.append(r)
    audio = out/"audio"
    audio.mkdir(exist_ok=True)
    mixed = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for i, (row, reason) in enumerate(pool.map(lambda r:materialize(r,audio),filtered),1):
            if row is None:
                skipped[reason] += 1
            elif row["sha256"] in used_pcm:
                skipped["duplicate_or_control_pcm"] += 1
            else:
                used_pcm.add(row["sha256"])
                mixed.append(row)
            if i%25==0 or i==len(filtered):
                print(f"PCM {i}/{len(filtered)}; mixed пригодных по формату: {len(mixed)}",flush=True)
    if len(mixed) < MIN_MIXED:
        raise ValueError(f"Мало пригодных смешанных записей: {len(mixed)} (<{MIN_MIXED})")
    mono = select_mono(get(args.mono_panel),len(mixed),used_texts,used_pcm)
    rows = mixed+mono
    atomic(out/"panel.LOCAL.json",rows)
    atomic(out/"preparation.json",dict(skipped=dict(skipped),panel_sha256=file_sha(out/"panel.LOCAL.json")))
    preview(out,rows)
    return rows


def validate_rows(rows, excluded, blocked):
    texts, hashes = set(excluded), set(blocked)
    counts = Counter()
    for r in rows:
        if r["split"]!="train" or key(r["text"]) in texts or r["sha256"] in hashes:
            raise ValueError("Пересечение текста/PCM или split")
        if r["language"]=="mixed":
            if (r["source"]!=inv.REPO or r["revision"]!=REV or r["label_kind"]!="read_script_unverified"
                    or r["speaker"] is not None or not r["remote"].startswith("Russian/")
                    or text_label(r["text"])!=r["text"]):
                raise ValueError("Нарушена идентичность SwitchLingua")
        elif (r["source"],r["language"]) not in {("google/fleurs","ru"),("common_voice_spontaneous_6.0","en")}:
            raise ValueError("Неизвестный моноязычный источник")
        read_audio(Path(r["audio"]),r["sha256"])
        counts[r["language"]]+=1
        texts.add(key(r["text"]))
        hashes.add(r["sha256"])
    if counts["mixed"]<MIN_MIXED or counts["ru"]!=counts["en"] or counts["ru"]<max(32,counts["mixed"]//4):
        raise ValueError("Не соблюдены минимумы и баланс защитного replay")
    return dict(counts)


def compare_controls(model,decode,jobs,out,identity):
    import numpy as np
    cases, mismatches = [], []
    for i, j in enumerate(jobs,1):
        ref = j["ref"]
        path = out/"scores"/(ref["id"]+".json")
        if path.exists():
            c = get(path)
            if c["identity"]!=identity or c["id"]!=ref["id"]:
                raise ValueError("Изменены контрольные данные")
        else:
            pcm,flat = production_pcm(protection.pcm_for(j))
            c = dict(id=ref["id"],identity=identity,scores={})
            for arm in (("adapter","baseline") if i%2 else ("baseline","adapter")):
                ft.set_adapter_enabled(model,arm=="adapter")
                row = (dict(text="",output="",language=None,error=None,changes=0,retry=0,ms=0.)
                       if flat else decode(np.pad(pcm,(1600,1600)),False))
                if row["error"]:
                    raise RuntimeError("Техническая ошибка контрольного ASR")
                c["scores"][arm] = score(ref,dict(row,gain=1.,pad=0 if flat else 1600))
            atomic(path,c)
        parity = audit.PARITY if j["pcm"] is None else ("words","edits","exact","exact_n","empty","noise_output","error")
        if any(c["scores"]["baseline"][k]!=j["baseline"][k] for k in parity):
            mismatches.append(ref["id"])
        cases.append(c)
        if i%25==0 or i==len(jobs):
            print(f"Защитный replay {i}/{len(jobs)}",flush=True)
    return cases,mismatches


def evaluate(model,decode,rows,path,identity):
    # Оценка по дословной разметке внешних записей, без передачи текста модели.
    results = get(path) if path.exists() else dict(identity=identity,rows={})
    if results["identity"]!=identity:
        raise ValueError("Изменился внешний checkpoint")
    for i,r in enumerate(rows,1):
        if r["id"] not in results["rows"]:
            pcm = read_audio(Path(r["audio"]),r["sha256"])
            results["rows"][r["id"]] = cs.pair(model,decode,pcm,r["text"])
            atomic(path,results)
        if i%20==0 or i==len(rows):
            print(f"{path.stem}: {i}/{len(rows)}",flush=True)
    if set(results["rows"])!={r["id"] for r in rows}:
        raise ValueError("Несовпадение ID внешнего сравнения")
    result = cs.mixed_metrics(list(results["rows"].values()))
    short = [results["rows"][r["id"]] for r in rows
             if sum(scripts(w)=={"LATIN"} for w in tokens(r["text"])) <= 2]
    result["short_en_insert"] = cs.mixed_metrics(short)
    return result


def train(args,out,rows,dev,test,jobs,identity,report):
    import mlx.core as mx
    model,_ = ft.acquire_model()
    ft.inject(model)
    example = ft.make_example(model,rows[0])
    ft.set_adapter_enabled(model,False)
    base = float(ft.loss_fn(model,example).item())
    ft.set_adapter_enabled(model,True)
    if not math.isfinite(base) or abs(float(ft.loss_fn(model,example).item())-base)>.01:
        raise RuntimeError("Нулевой адаптер изменяет baseline")
    report["forward_max_error"] = ft.check_forward(model,example)
    decode,_,_ = audit.load_decoder(model)
    options = []
    for epoch in range(1,cs.EPOCHS+1):
        journal = out/f"epoch-{epoch}.json"
        path = out/f"epoch-{epoch}.safetensors"
        if journal.exists():
            meta = get(journal)
            if meta.get("panel")!=identity:
                raise ValueError("Checkpoint от других данных")
            cs.restore(model,path,meta["sha256"])
        else:
            meta = dict(cs.train_epoch(model,rows,epoch,out),panel=identity)
            atomic(journal,meta)
        for strength in (.5,1.):
            cs.restore(model,path,meta["sha256"],strength)
            ident = dict(panel=identity,sha256=meta["sha256"],strength=strength)
            m = evaluate(model,decode,dev,out/f"dev-{epoch}-{strength}.LOCAL.json",ident)
            options.append(dict(epoch=epoch,strength=strength,sha256=meta["sha256"],mixed=m,feasible=cs.improved(m)))
            report["dev"] = options
            atomic(out/"share.json",report)
        cs.restore(model,path,meta["sha256"])
    eligible = [r for r in options if r["feasible"]]
    chosen = min(eligible or options,key=lambda r:(r["mixed"]["adapter"]["en_edits"],
                 r["mixed"]["adapter"]["edits"],-r["mixed"]["adapter"]["exact"]))
    report["selected"] = {k:v for k,v in chosen.items() if k!="mixed"}
    cs.restore(model,out/f'epoch-{chosen["epoch"]}.safetensors',chosen["sha256"],chosen["strength"])
    ft.set_adapter_enabled(model,False)
    if abs(float(ft.loss_fn(model,example).item())-base)>.01:
        raise RuntimeError("Изменился loss замороженной базы")
    ident=dict(panel=identity,sha256=chosen["sha256"],strength=chosen["strength"])
    report["external_check"] = evaluate(model,decode,test,out/"external-check.LOCAL.json",ident)
    atomic(out/"share.json",report)
    cases,mismatch=compare_controls(model,decode,jobs,out/"regression",ident)
    report["regression"] = pilot.metrics(cases)
    report["baseline_mismatches"] = len(mismatch)
    report["protected"] = cs.protect(cases,[j["ref"] for j in jobs])
    short_ms=sorted(c["scores"]["adapter"]["ms"] for c in cases
                    if c["scores"]["baseline"]["exact_n"] and c["scores"]["baseline"]["seconds"]<=3.5)
    report["short_p95_ms"]=short_ms[max(0,math.ceil(.95*len(short_ms))-1)] if short_ms else None
    result = report["external_check"]
    a,b=result["baseline"],result["adapter"]
    sa,sb=(result["short_en_insert"][arm] for arm in ("baseline","adapter"))
    short_ok=(sa["n"]>=5 and sb["en_edits"]<=sa["en_edits"] and sb["edits"]<=sa["edits"]
              and sb["exact"]>=sa["exact"])
    report["short_insert_protected"]=short_ok
    report["screen_pass"] = bool(chosen["feasible"] and cs.improved(result)
        and b["edits"]<=.9*a["edits"] and b["exact"]>=a["exact"]+3
        and not mismatch and report["protected"] and short_ok
        and report["short_p95_ms"] is not None and report["short_p95_ms"]<=1500)
    report["status"] = "candidate_research_only" if report["screen_pass"] else "not_accepted"
    report["memory"] = ft.usage(mx)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase",choices=("prepare","train"),required=True)
    parser.add_argument("--allow-noncommercial",action="store_true")
    parser.add_argument("--accept-script-labels",action="store_true")
    parser.add_argument("--inventory",type=Path,default=inv.OUT)
    parser.add_argument("--external",type=Path,default=human.OUT)
    parser.add_argument("--mono-panel",type=Path,default=cs.MONO)
    parser.add_argument("--output",type=Path,default=OUT)
    args=parser.parse_args()
    if not args.allow_noncommercial or (args.phase=="train" and not args.accept_script_labels):
        parser.error("Требуется --allow-noncommercial; train также требует --accept-script-labels после проверки review.LOCAL.html")
    out=resolve_report_path(args.output)
    out.mkdir(parents=True,exist_ok=True)
    import fcntl
    with (out/"research.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        report=dict(protocol="switchlingua-adapter-v1",status="incomplete",phase=args.phase,
                    product_switch=False,license=inv.LICENSE,training_label_kind="read_script_unverified",
                    speaker_disjoint_verified=False,external_previously_inspected=True)
        try:
            # Ни в одном случае не скачиваем заново прежние корпуса.
            external,external_sha=human.panel(args.external)
            dev,test=split_external(external)
            old,_=audit.frozen(ft.AUDIT.parent)
            jobs,control_identity=protection.prepare(ft.AUDIT.parent,protection.DEFAULT_PANEL,protection.CV6)
            excluded,blocked=blocked_data(old["records"],external,jobs)
            ident=fingerprint(args,control_identity,external_sha)
            marker=out/"fingerprint.json"
            if marker.exists() and get(marker)!=ident:
                raise ValueError("Изменены входы/код: задай новый --output")
            if args.phase=="prepare":
                atomic(marker,ident)
                if not (out/"preparation.json").exists():
                    prepare(args,out,excluded,blocked)
            elif not marker.exists() or not (out/"preparation.json").exists():
                raise ValueError("Сначала выполни подготовку")
            prep=get(out/"preparation.json")
            identity=file_sha(out/"panel.LOCAL.json")
            if prep["panel_sha256"]!=identity:
                raise ValueError("Изменён manifest обучения")
            rows=get(out/"panel.LOCAL.json")
            report["train"]=validate_rows(rows,excluded,blocked)
            report["train_seconds"]=round(sum(r["seconds"] for r in rows),2)
            report["skipped"]=prep["skipped"]
            report["external_counts"]=dict(dev=len(dev),check=len(test),controls=len(jobs))
            report["panel_sha256"]=identity
            if args.phase=="prepare":
                report["status"]="prepared_for_script_label_pilot"
                print("Локальная выборочная проверка:",out/"review.LOCAL.html",flush=True)
            else:
                train(args,out,rows,dev,test,jobs,identity,report)
        except (Exception,KeyboardInterrupt) as exc:
            report.update(status="blocked",error_type=type(exc).__name__)
            raise
        finally:
            atomic(out/"share.json",report)
            print("Для передачи только:",out/"share.json",flush=True)


if __name__=="__main__":
    main()
