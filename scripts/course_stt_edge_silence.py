"""Причинная проверка начальной цифровой тишины на сохранённой панели.

Ни слова, ни маска, ни параметры модели не меняются. Никакого VAD, gain,
удаления ненулевых сэмплов, обрезания хвоста или пауз внутри реплики.
"""
import argparse
import os
from pathlib import Path
import time

from course_qwen_mask_audit import tokens
from course_qwen_runtime import QwenSTT, REVISION, VERSIONS, RATE, STTBackendError
from course_stt_phonetics import CV6, PLAN, load_pcm, score, select_controls
from course_stt_quality import atomic, file_sha, get, verified_panel
from report_paths import REPORTS, resolve_report_path

ARMS = ("original", "cap_zeros", "cap_plus_600")
KEEP = RATE // 5  # 200 мс цифровой тишины + 100 мс штатного padding Qwen
ADD = RATE * 6 // 10
DEFAULT_PANEL = REPORTS / "stt-phonetics-v1"
DEFAULT_OUT = REPORTS / "stt-edge-silence-v1"


def prepare(audio):
    """Только точные нули PCM: даже один ненулевой сэмпл сохраняется."""
    import numpy as np
    nonzero = np.flatnonzero(audio)
    if not nonzero.size:
        # Не укорачивать фон/тишину и не заставлять декодировать flat PCM.
        return dict(original=audio, cap_zeros=audio, cap_plus_600=audio), {
            "flat_zero": True, "lead_zero_ms": None, "tail_zero_ms": None,
            "removed_ms": 0, "added_ms": 0}
    lead = int(nonzero[0])
    tail = len(audio) - 1 - int(nonzero[-1])
    remove = max(0, lead - KEEP)
    capped = audio[remove:]
    shifted = np.pad(capped, (ADD, 0))
    return dict(original=audio, cap_zeros=capped, cap_plus_600=shifted), {
        "flat_zero": False, "lead_zero_ms": lead * 1000 / RATE,
        "tail_zero_ms": tail * 1000 / RATE, "removed_ms": remove * 1000 / RATE,
        "added_ms": ADD * 1000 / RATE}


def confusion(reference, hypothesis):
    """Публичный отчёт: только заранее определённые категории, не слова диктора."""
    a, b = tokens(reference), tokens(hypothesis)
    if not b:
        return "empty"
    if a == b:
        return "exact"
    if a[:2] == ["am", "i"]:
        if b[:2] == ["m", "i"]:
            return "letters_m_i"
        if b[:2] == ["m", "a"]:
            return "letters_m_a"
        if b[:2] == ["i", "am"]:
            return "inverted_to_statement"
        if b[:2] == ["am", "i"]:
            return "correct_prefix_other_error"
        return "other_prefix"
    if a[:2] == ["m", "i"] and b[:2] == ["am", "i"]:
        return "letters_to_words"
    return "other_error"


def metric(reference, hypothesis, kind, status):
    m = score(reference, hypothesis, kind, status)
    m["error_kind"] = (confusion(reference, hypothesis) if m["exact"] is not None
                       else None)
    return m


def prepare_jobs(panel, cv6):
    prior = get(panel/"share.json")
    local = get(panel/"transcripts.LOCAL.json")
    if (prior.get("protocol") != "phonetic-pairs-v1" or prior.get("complete") is not True
            or prior.get("model_revision") != REVISION or prior.get("versions") != VERSIONS
            or prior.get("mask") != os.environ.get("AI_TUTOR_QWEN_MASK", "1")
            or prior.get("processed") != prior.get("total")):
        raise ValueError("Нужен завершённый отчёт прежней панели с тем же Qwen/маской")
    expected = prior["rows"]
    phone = sorted(verified_panel(panel), key=lambda r: r["case_index"])
    if any(type(r["case_index"]) is not int or not 0 <= r["case_index"] < len(PLAN)
           or r.get("source") != "reviewed_svelte_transport" for r in phone):
        raise ValueError("Неверная панель телефона")
    if len({r["case_index"] for r in phone}) != len(phone):
        raise ValueError("Дублирование записи телефона")
    controls = []
    if prior["cv6_available"]:
        controls, coverage = select_controls(verified_panel(cv6))
        if coverage != prior["human_control_coverage"]:
            raise ValueError("Изменилась выборка CV6")
    jobs = [(panel, r, "phone", r["case_index"]) for r in phone]
    jobs += [(cv6, r, "cv6", f"cv6-{i+1}") for i, r in enumerate(controls)]
    if not jobs or len(jobs) != len(expected) or len(jobs) != len(local) or len(jobs) != prior["total"]:
        raise ValueError("Не совпадают объём и состав прежнего прогона")
    result = []
    for (root, row, source, cid), old, old_private in zip(jobs, expected, local):
        if (old["case_id"] != cid or old_private["case_id"] != cid
                or old["source"] != source or old_private["source"] != source
                or old_private["clip"] != row["id"]
                or old_private["reference"] != row["reference"]):
            raise ValueError("Изменился идентификатор или дословный эталон")
        if old.get("status") == "technical_error":
            raise ValueError("Прошлый baseline не завершён без ошибок")
        if source == "phone":
            c = PLAN[cid]
            if old["variant"] != c["variant"] or old["condition"] != f'{c["variant"]}/{c["wait_ms"]}ms':
                raise ValueError("Изменилась последовательность случаев")
            plan_match = tokens(row["reference"]) == tokens(c["text"])
            if old["plan_match"] != plan_match:
                raise ValueError("Изменилась фактическая реплика")
            kind = row["scoring"] if plan_match else "unscored"
        else:
            if old["variant"] != row["control"]:
                raise ValueError("Изменилась группа CV6")
            kind = row["scoring"]
        # Сверяем метрики приватной гипотезы с переданным численным отчётом.
        prior_metric = score(row["reference"], old_private["hypothesis"], kind, old["status"])
        if any(prior_metric[k] != old[k] for k in prior_metric):
            raise ValueError("Несовместимая прежняя метрика")
        result.append(dict(cid=cid, source=source, variant=old["variant"],
                           kind=kind, reference=row["reference"], pcm=load_pcm(root,row),
                           old=old, old_hypothesis=old_private["hypothesis"]))
    return result


def decode(backend, pcm, reference, kind):
    start = time.perf_counter()
    result = backend.recognize(pcm, None)  # без текста, языка задания или ключа
    latency = round((time.perf_counter() - start) * 1000)
    status = getattr(backend, "last_decode_status", "unrecognized")
    hypothesis = result.text if result else ""
    r = dict(status=status, language=result.language if result else None,
             mask_recovered=bool(result and (result.diagnostics or {}).get("mask_recovered")),
             latency_ms=latency, **metric(reference, hypothesis, kind, status))
    return hypothesis, r


def aggregate(rows, arm):
    groups = {}
    for name in ("all", "phone", "am_i_pairs", "cv6"):
        selected = [r for r in rows if name == "all" or r["source"] == name
                    or name == "am_i_pairs" and r["source"] == "phone"
                    and r["variant"] in ("em_like", "am_like")]
        scored = [r for r in selected if r["arms"][arm]["exact"] is not None]
        words = sum(r["arms"][arm]["words"] for r in scored)
        edits = sum(r["arms"][arm]["edits"] for r in scored)
        groups[name] = dict(scored=len(scored), exact=sum(r["arms"][arm]["exact"] for r in scored),
                            words=words, edits=edits, wer_pct=round(100*edits/words,2) if words else None)
    return groups


def contrasts(rows, left, right):
    changed = improved = regressed = new_empty = noise = 0
    for r in rows:
        a, b = r["arms"][left], r["arms"][right]
        changed += int(r["comparisons"][f"{left}:{right}"])
        improved += int(a["exact"] is False and b["exact"] is True)
        regressed += int(a["exact"] is True and b["exact"] is False)
        new_empty += int(a["status"] == "recognized" and b["status"] != "recognized")
        noise += int(a["noise_output"] is False and b["noise_output"] is True)
    return dict(changed=changed, improved=improved, regressed=regressed,
                new_empty=new_empty, new_noise=noise)


def gate(rows, complete):
    if not complete or not all(r["baseline_parity"] for r in rows):
        return "inconclusive"
    a, b = aggregate(rows,"original"), aggregate(rows,"cap_zeros")
    diff = contrasts(rows,"original","cap_zeros")
    # Только ворота следующей независимой проверки, не разрешение выпуска.
    if (b["am_i_pairs"]["exact"] - a["am_i_pairs"]["exact"] >= 2
            and a["am_i_pairs"]["scored"] == b["am_i_pairs"]["scored"] == 8
            and all(b[k]["edits"] <= a[k]["edits"] for k in a)
            and not (diff["regressed"] or diff["new_empty"] or diff["new_noise"])):
        return "independent_validation_required"
    return "no_clear_benefit"


def run(panel, cv6, output, *, backend_factory=QwenSTT):
    os.umask(0o077)
    if output.exists():
        raise ValueError("Укажи новый каталог отчёта, прежний не перезаписывается")
    jobs = prepare_jobs(panel, cv6)
    output.mkdir(parents=True, mode=0o700)
    provenance = {name: file_sha(panel/name) for name in
                  ("share.json", "references.json", "blind.json", "transcripts.LOCAL.json")}
    rows, local = [], []
    backend = backend_factory()
    load_ms = None

    def save(complete):
        atomic(output/"transcripts.LOCAL.json", local)
        atomic(output/"share.json", dict(protocol="edge-silence-v1", complete=complete,
              model_revision=REVISION, mask=os.environ.get("AI_TUTOR_QWEN_MASK","1"),
              versions=VERSIONS, provenance=provenance, load_ms=load_ms,
              processed=len(rows), total=len(jobs), parity=sum(r["baseline_parity"] for r in rows),
              metrics={arm:aggregate(rows,arm) for arm in ARMS},
              cap_vs_original=contrasts(rows,"original","cap_zeros"),
              add_vs_cap=contrasts(rows,"cap_zeros","cap_plus_600"),
              verdict=gate(rows,complete), rows=rows,
              limits=["Одна ранее исследованная сессия; не независимая валидация.",
                      "Удалены только точные начальные нули сверх 200 мс, хвост и ненулевая речь не меняются.",
                      "Дополнительные 600 мс нулей — искусственное воздействие на тот же сигнал.",
                      "Отчёт не доказывает момент начала фонемы или качество произношения."]))
    try:
        start=time.perf_counter()
        backend.start()
        load_ms=round((time.perf_counter()-start)*1000)
        for i,j in enumerate(jobs):
            arms, signal = prepare(j["pcm"])
            decoded, metrics, cached = {}, {}, {}
            # Исходный режим всегда вычисляется; одинаковые PCM не декодировать дважды.
            for arm in ARMS:
                pcm = arms[arm]
                key = pcm.tobytes()
                if key not in cached:
                    cached[key] = decode(backend,pcm,j["reference"],j["kind"])
                hyp,result = cached[key]
                decoded[arm] = hyp
                metrics[arm] = dict(**result, reused_pcm=(arm != "original" and any(
                    arms[p].tobytes() == key for p in ARMS[:ARMS.index(arm)])))
            original = metrics["original"]
            old = j["old"]
            parity = (decoded["original"] == j["old_hypothesis"]
                      and all(original[k] == old[k] for k in
                              ("exact","edits","words","noise_output","status","language","mask_recovered")))
            rows.append(dict(case_id=j["cid"],source=j["source"],variant=j["variant"],
                signal=signal,baseline_parity=parity,arms=metrics,
                comparisons={f"{a}:{b}":tokens(decoded[a])!=tokens(decoded[b]) for a,b in
                             (("original","cap_zeros"),("cap_zeros","cap_plus_600"))}))
            local.append(dict(case_id=j["cid"],source=j["source"],reference=j["reference"],hypotheses=decoded))
            save(False)
            print(f"Qwen replay: {i+1}/{len(jobs)}",flush=True)
        save(True)
    finally:
        backend.close()
        if not rows:
            save(False)
    print("Для передачи только:",output/"share.json",flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--panel",type=Path,default=DEFAULT_PANEL)
    parser.add_argument("--cv6",type=Path,default=CV6)
    parser.add_argument("--output",type=Path,default=DEFAULT_OUT)
    a=parser.parse_args()
    run(resolve_report_path(a.panel),a.cv6.expanduser(),resolve_report_path(a.output))


if __name__=="__main__":
    main()
