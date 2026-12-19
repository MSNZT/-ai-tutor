"""Небольшой парный аудит текущего STT, без подсказок, обучения и нового стека."""
import argparse
from collections import defaultdict
import os
from pathlib import Path
import time
import wave

from course_qwen_mask_audit import tokens, distance
from course_qwen_runtime import QwenSTT, REVISION, VERSIONS, RATE, STTBackendError
from course_stt_quality import (verified_panel, checked_audio, signal_metrics,
                                atomic, sha, rank)
from report_paths import REPORTS, resolve_report_path
from course_stt_record import validate_capture_probe

CV6 = Path.home() / "ai-tutor-validation/stt-cv6-ru-en"


def case(text, variant, wait_ms=0, repeat=1, *, kind="speech", note=""):
    instruction = note or "Произнеси естественно, без нарочитого растягивания."
    return dict(text=text, variant=variant, wait_ms=wait_ms, repeat=repeat,
                kind=kind, instruction=instruction)


def pair(variant, wait_ms, repeat):
    # Это субъективные обозначения двух способов произнесения владельцем,
    # не IPA и не оценка правильности звука.
    return case("Am I Alex?", variant, wait_ms, repeat,
                note="Произнеси так, как в своём эксперименте: " +
                ("«Эм Ай Алекс»." if variant == "em_like" else "«Ам Ай Алекс»."))


# В каждом повторе обе артикуляции, обе задержки; порядок второй серии обратный.
# Остальные реплики — независимые контрасты, а не только правильный ответ.
PLAN = (
    pair("em_like", 0, 1),
    pair("am_like", 600, 1),
    pair("am_like", 0, 1),
    pair("em_like", 600, 1),
    case("I am Alex.", "statement"),
    case("M I Alex", "letters", note="Произнеси английские названия букв M и I, затем Alex."),
    case("Am I Sam?", "different_name"),
    case("Hi", "short_hi"),
    pair("em_like", 600, 2),
    pair("am_like", 0, 2),
    pair("am_like", 600, 2),
    pair("em_like", 0, 2),
    case("I", "short_i"),
    case("Can I?", "other_question"),
    case("Что значит am?", "mixed"),
    case("", "background", kind="noise", note="Ничего не говори. Запиши 1–2 секунды обычного фона."),
)

# Полные человеческие записи из уже скачанного CV6 (не TTS). Они могут
# содержать совпадающие сочетания, но родной язык диктора не подтверждён.
PATTERNS = (("am_i", ("am", "i")), ("i_am", ("i", "am")),
            ("im", ("i'm",)), ("hi", ("hi",)), ("can_i", ("can", "i")))


def contains(words, pattern):
    return any(tuple(words[i:i+len(pattern)]) == pattern
               for i in range(len(words)-len(pattern)+1))


def select_controls(refs):
    eligible = [r for r in refs if r.get("language") == "en"
                and r.get("source") == "common_voice_spontaneous_6.0"
                and 0 < float(r["seconds"]) <= 8 and r.get("reference")]
    used = set()
    rows, coverage = [], {}
    for label, pattern in PATTERNS:
        candidates = [r for r in eligible if contains(tokens(r["reference"]), pattern)]
        # Начальная позиция лучше сопоставима с коротким Am I, далее короткие
        # целые записи. Никакой нарезки или выбора по результатам модели.
        candidates.sort(key=lambda r: (tuple(tokens(r["reference"])[:len(pattern)]) != pattern,
                                       float(r["seconds"]), rank(r["id"])))
        selected = []
        for r in candidates:
            if r["sha256"] in used:
                continue
            used.add(r["sha256"])
            selected.append(dict(r, control=label, scoring="verbatim"))
            if len(selected) == 2:
                break
        rows.extend(selected)
        coverage[label] = {"candidates": len(candidates), "selected": len(selected)}
    return rows, coverage


def load_pcm(root, row):
    import numpy as np
    path = checked_audio(root, row)
    with wave.open(str(path), "rb") as w:
        if (w.getnchannels(), w.getsampwidth(), w.getframerate()) != (1, 2, RATE):
            raise ValueError("Ожидался PCM16 mono 16 kHz")
        n = w.getnframes()
        if not 0 < n <= RATE*10 or abs(n/RATE-float(row["seconds"])) > 1/RATE:
            raise ValueError("Неверная длительность контрольного клипа")
        raw = w.readframes(n)
    if len(raw) != n*2 or sha(raw) != row["sha256"]:
        raise ValueError("Хеш/размер PCM не совпадает с панелью")
    # Тот же переход, что в course_remote_audio.RemoteAudio.capture().
    return np.frombuffer(raw, dtype="<i2").astype(np.float32)/32768.0


def score(reference, hypothesis, kind, status):
    if status == "technical_error" or kind == "unscored":
        return {"exact": None, "edits": None, "words": None, "noise_output": None}
    if kind == "noise":
        return {"exact": None, "edits": None, "words": None, "noise_output": bool(hypothesis.strip())}
    a, b = tokens(reference), tokens(hypothesis)
    if not a:
        return {"exact": None, "edits": None, "words": None, "noise_output": None}
    # Не исправлять слова, порядок, аббревиатуры или грамматику.
    return {"exact": a == b, "edits": distance(a, b), "words": len(a), "noise_output": None}


def aggregate(rows):
    groups = defaultdict(list)
    for r in rows:
        groups[r["condition"]].append(r)
    result = {}
    for condition, rr in groups.items():
        scored = [r for r in rr if r["exact"] is not None]
        words = sum(r["words"] for r in scored)
        result[condition] = {"recorded": len(rr), "scored": len(scored),
                             "exact": sum(r["exact"] for r in scored),
                             "wer_pct": round(100*sum(r["edits"] for r in scored)/words, 2) if words else None,
                             "unclear_onset": sum(r.get("beginning_audible") is False for r in rr),
                             "technical_errors": sum(r["status"] == "technical_error" for r in rr),
                             "noise_outputs": sum(r["noise_output"] is True for r in rr)}
    return result


def paired_summary(rows):
    by_case={r["case_id"]:r for r in rows if r["source"]=="phone"}
    pairs=[]
    for wait in (0,600):
        for repeat in (1,2):
            ids={r["variant"]:i for i,r in enumerate(PLAN) if r["variant"] in ("em_like","am_like")
                 and r["wait_ms"]==wait and r["repeat"]==repeat}
            em=by_case.get(ids["em_like"],{}).get("exact")
            am=by_case.get(ids["am_like"],{}).get("exact")
            pairs.append(dict(wait_ms=wait,repeat=repeat,em_exact=em,am_exact=am,
                              comparable=em is not None and am is not None))
    return pairs


def evaluate(panel, cv6=CV6, *, backend_factory=QwenSTT):
    # Читаем и верифицируем всю очередь до модели, в том числе пропуски.
    os.umask(0o077)
    panel = panel.resolve()
    phone = sorted(verified_panel(panel), key=lambda r: r["case_index"])
    if any(type(r["case_index"]) is not int or not 0 <= r["case_index"] < len(PLAN)
           or r.get("source") != "reviewed_svelte_transport" for r in phone):
        raise ValueError("Нужна новая панель --phonetic-pairs")
    if len({r["case_index"] for r in phone}) != len(phone):
        raise ValueError("Повтор индекса фонетического случая")
    for r in phone:
        capture=validate_capture_probe(r["capture"])
        if len(capture["measurements"])!=1 or not capture["measurements"][0]["flush_ok"]:
            raise ValueError("Неполная протокольная запись")
        if (capture["measurements"][0]["frames"]*RATE//capture["initial"]["context_sample_rate"])/RATE != float(r["seconds"]):
            raise ValueError("Размер записи не соответствует протоколу")
        c=PLAN[r["case_index"]]
        expected_kind="noise" if c["kind"]=="noise" else "verbatim"
        if not capture["measurements"][0]["beginning_audible"]:expected_kind="unscored"
        if r["scoring"]!=expected_kind:
            raise ValueError("Некорректная подтверждённая разметка")
    controls = []
    coverage = {label: {"candidates": 0, "selected": 0} for label, _ in PATTERNS}
    cv6_available = (cv6/"blind.json").is_file() and (cv6/"references.json").is_file()
    if cv6_available:
        controls, coverage = select_controls(verified_panel(cv6))
    jobs = [(panel, r, "phone") for r in phone] + [(cv6, r, "cv6") for r in controls]
    # Маленькая панель: заранее проверяем PCM и фиксируем порядок.
    verified = [(root, row, source, load_pcm(root, row)) for root, row, source in jobs]
    public, local = [], []
    backend = backend_factory()
    start = time.perf_counter()
    meta = None
    def save(complete):
        atomic(panel/"transcripts.LOCAL.json", local)
        atomic(panel/"share.json", dict(protocol="phonetic-pairs-v1", complete=complete,
              model_revision=REVISION, versions=VERSIONS, mask=os.environ.get("AI_TUTOR_QWEN_MASK","1"),
              load_ms=meta, expected_phone_cases=len(PLAN), recorded_phone_cases=len(phone),
              missing_phone_cases=sorted(set(range(len(PLAN)))-{r["case_index"] for r in phone}),
              cv6_available=cv6_available, human_control_coverage=coverage,
              native_speaker_verified=False, processed=len(public), total=len(jobs),
              by_condition=aggregate(public), pairs=paired_summary(public), rows=public,
              limits=["Одна телефонная сессия; артикуляция и сохранность начала оценены самим диктором.",
                      "Задержка до сигнала задаётся в интерфейсе, реальное начало речи не измерено точно.",
                      "CV6 — целые человеческие записи с эталонами, родной язык неизвестен; иной тракт захвата.",
                      "Никакого изменения модели, настройки по этой панели или допуска в продукт."]))
    try:
        backend.start()
        meta=round((time.perf_counter()-start)*1000)
        for i, (_, row, source, pcm) in enumerate(verified):
            # На вход — только PCM; второй аргумент технический, пустой, не эталон.
            t=time.perf_counter()
            try:
                result=backend.recognize(pcm, None)
                hypothesis=result.text if result else ""
                status=getattr(backend,"last_decode_status","unrecognized")
                language=result.language if result else None
                mask_recovered=bool(result and (result.diagnostics or {}).get("mask_recovered"))
            except STTBackendError:
                hypothesis="";status="technical_error";language=None;mask_recovered=False
            latency=round((time.perf_counter()-t)*1000)
            if source=="phone":
                index=row["case_index"];c=PLAN[index]
                capture=row["capture"]
                condition=f'{c["variant"]}/{c["wait_ms"]}ms'
                variant=c["variant"];beginning=capture["measurements"][0]["beginning_audible"]
                plan_match=tokens(row["reference"])==tokens(c["text"])
                # Не приписывать пользовательской записи "правильный" текст
                # даже если выбранная в плане фраза была другой.
                case_id=index
            else:
                capture=None;condition="cv6/"+row["control"];variant=row["control"]
                beginning=None;plan_match=None;case_id=f"cv6-{i-len(phone)+1}"
            r=dict(case_id=case_id, source=source, condition=condition, variant=variant,
                   beginning_audible=beginning, capture=capture, plan_match=plan_match,
                   signal=signal_metrics(pcm), latency_ms=latency,
                   status=status, language=language, mask_recovered=mask_recovered,
                   **score(row["reference"],hypothesis,
                           "unscored" if plan_match is False else row["scoring"],status))
            public.append(r)
            local.append(dict(case_id=case_id, source=source, clip=row["id"],
                              reference=row["reference"], hypothesis=hypothesis,
                              status=status))
            save(False)
            print(f"Qwen: {i+1}/{len(jobs)}",flush=True)
            if status=="technical_error":
                raise STTBackendError("Технический сбой рабочего Qwen, неполный отчёт сохранён")
        save(True)
    finally:
        backend.close()
        if not public:
            save(False)
    print("Для передачи только:",panel/"share.json",flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--panel",type=Path,default=REPORTS/"stt-phonetics-v1")
    p.add_argument("--cv6",type=Path,default=CV6)
    a=p.parse_args()
    evaluate(resolve_report_path(a.panel),a.cv6.expanduser())


if __name__=="__main__":
    main()
