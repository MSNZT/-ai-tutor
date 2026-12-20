#!/usr/bin/env python3
"""36 реплик VoxCPM2 -> Groq; одинаковые WAV, пары с/без промпта."""
import argparse
from collections import defaultdict
from getpass import getpass
import importlib.metadata
import math
import os
from pathlib import Path
import statistics
import time

from course_stt_codeswitch import (TTS_REPO, pcm16, read_wav, save_wav,
                                   voice_reference, score)
from course_stt_quality import atomic, file_sha, get
from report_paths import REPORTS, resolve_report_path

OUT = REPORTS / "stt-groq-synthetic-v1"
MODELS = {"large-v3": "whisper-large-v3", "turbo": "whisper-large-v3-turbo"}
PROMPTS = {
    "neutral": None,
    "mixed-prompt": (
        "Привет, how are you? Давай обсудим наш project, deploy на staging и daily meeting. "
        "I think this is right, а потом скажем bye."
    ),
}
TEXTS = [
    "Hi!",
    "Am I right?",
    "I am Alex.",
    "Is it a ship or a sheep?",
    "I don't think so.",
    "I would rather stay at home.",
    "I've been learning English for three months.",
    "If I had known about it, I would have called you.",
    "Не знаю.",
    "Можно повторить немного медленнее?",
    "Почему здесь используется прошедшее время?",
    "Я понимаю отдельные слова, но не понимаю предложение целиком.",
    "Давай попробуем ещё раз без подсказок.",
    "Можно сказать Hi?",
    "Как переводится Am I right?",
    "Что означает слово through?",
    "Я хотел сказать I don't understand.",
    "Как правильно произносится comfortable?",
    "Можно вместо этого сказать See you later?",
    "Am I right? Я правильно сказал?",
    "I am tired. Это значит, что я устал?",
    "Nice to meet you. А как можно ответить?",
    "I've never been there. Почему здесь используется never?",
    "В чём разница между Hi и Hello?",
    "Почему в предложении I am happy используется am?",
    "Слово ship произносится иначе, чем sheep?",
    "Am I right или всё-таки I'm right?",
    "Если я скажу I can swim вместо I can't swim, смысл изменится?",
    "Чем отличаются I lived here и I've lived here?",
    "I is Alex.",
    "She don't like it.",
    "Yesterday I go to school.",
    "He have two brothers.",
    "Почему нельзя сказать I am agree?",
    "Я сказал He don't know, это правильно?",
    "Можно сказать She are happy или нужно She is happy?",
]
CORRECTED = {30: "I am Alex", 31: "She doesn't like it",
             32: "Yesterday I went to school", 33: "He has two brothers",
             34: "I agree", 35: "He doesn't know", 36: "She is happy She is happy"}


def group(i):
    if i <= 8 or 30 <= i <= 33:
        return "en"
    return "ru" if 9 <= i <= 13 else "mixed"


def wav_path(out, i):
    return out / "audio" / f"{i:02d}.wav"


def prepare(out, reference):
    from huggingface_hub import snapshot_download
    from voxcpm2_benchmark import setup, render
    reference = voice_reference(reference)
    snapshot = Path(snapshot_download(TTS_REPO, local_files_only=True))
    state_path = out / "manifest.LOCAL.json"
    code = Path(__file__).parent
    fingerprint = dict(model=TTS_REPO, revision=snapshot.name, text=TEXTS,
                       ref_sha256=file_sha(reference), seed=42, steps=7, cfg=2.,
                       versions={p: importlib.metadata.version(p) for p in ("mlx", "mlx-audio")},
                       code={p: file_sha(code/p) for p in (Path(__file__).name,
                             "voxcpm2_benchmark.py", "course_stt_codeswitch.py")})
    state = get(state_path) if state_path.exists() else dict(fingerprint=fingerprint, clips={})
    if state["fingerprint"] != fingerprint:
        raise ValueError("Изменились параметры озвучки: выбери новый --output")
    clips = state["clips"]
    if not set(clips) <= {str(i) for i in range(1, len(TEXTS)+1)}:
        raise ValueError("Неизвестный WAV в манифесте")
    for key, row in clips.items():
        read_wav(wav_path(out, int(key)), row["sha256"])
    if len(clips) == len(TEXTS):
        print(f"Повторно использованы все {len(TEXTS)} WAV", flush=True)
        return
    print(f"VoxCPM2: уже готово {len(clips)}/{len(TEXTS)}", flush=True)
    mx, model, _ = setup("4bit")
    for i, text in enumerate(TEXTS, 1):
        if str(i) in clips:
            continue
        raw, rate, _ = render(mx, model, text, 7, ref=reference)
        pcm = pcm16(raw, rate)
        if pcm.min() == pcm.max():
            raise ValueError(f"VoxCPM2 выдал тишину: {i}")
        path = wav_path(out, i)
        save_wav(path, pcm)
        clips[str(i)] = dict(sha256=file_sha(path), seconds=len(pcm)/16000.)
        atomic(state_path, state)
        print(f"VoxCPM2 {len(clips)}/{len(TEXTS)}: {text}", flush=True)


def request_kwargs(wav, model, prompt):
    # Ни ID, ни эталон, ни корректный ответ не передаются в API.
    kwargs = dict(file=("speech.wav", wav), model=MODELS[model],
                  response_format="json", temperature=0.)
    if PROMPTS[prompt] is not None:
        kwargs["prompt"] = PROMPTS[prompt]
    return kwargs


def request(client, wav, model, prompt):
    started = time.perf_counter()
    for attempt in range(1, 4):
        t = time.perf_counter()
        try:
            result = client.audio.transcriptions.create(**request_kwargs(wav, model, prompt))
            text = result.text
            if not isinstance(text, str) or len(text) > 16000 or "\x00" in text:
                raise ValueError("Некорректный результат STT")
            return dict(text=text.strip(), output=text.strip(), error=None, retry=attempt-1,
                        ms=round((time.perf_counter()-t)*1000, 3),
                        wall_ms=round((time.perf_counter()-started)*1000, 3))
        except Exception as exc:
            code = getattr(exc, "status_code", None)
            if code != 429 or attempt == 3:
                # Не выводить сырой HTTP exception, URL или заголовки.
                raise RuntimeError(f"Groq: {type(exc).__name__}, HTTP {code}; результаты сохранены") from None
            try:
                delay = float(exc.response.headers.get("retry-after", "15"))
            except (TypeError, ValueError, AttributeError):
                delay = 15.
            if not math.isfinite(delay) or delay > 120:
                raise RuntimeError("Groq: длительный лимит, повтори команду позже") from None
            delay = max(1., delay) + 1.
            print(f"Лимит Groq: пауза {delay:.1f} с", flush=True)
            time.sleep(delay)


def metrics(rows):
    groups = defaultdict(list)
    for r in rows:
        groups["all"].append(r)
        groups[r["group"]].append(r)
        if r["id"] in CORRECTED:
            groups["intentional_wrong"].append(r)
    result = {}
    for label, batch in groups.items():
        scores = [r["score"] for r in batch]
        n = len(scores)
        words = sum(s["words"] for s in scores)
        en = sum(s["en_words"] for s in scores)
        ru = sum(s["ru_words"] for s in scores)
        ms = sorted(s["ms"] for s in scores)
        result[label] = dict(n=n, exact=sum(s["exact"] for s in scores), words=words,
                             edits=sum(s["edits"] for s in scores),
                             wer=round(100*sum(s["edits"] for s in scores)/words,2) if words else None,
                             en_wer=round(100*sum(s["en_edits"] for s in scores)/en,2) if en else None,
                             ru_wer=round(100*sum(s["ru_edits"] for s in scores)/ru,2) if ru else None,
                             corrections=sum(s["correction"] for s in scores),
                             empty=sum(s["empty"] for s in scores), retries=sum(s["retry"] for s in scores),
                             p50_ms=round(statistics.median(ms),2),
                             p95_ms=ms[math.ceil(.95*n)-1],
                             wall_p95_ms=sorted(r["wall_ms"] for r in batch)[math.ceil(.95*n)-1])
    return result


def compare(out, wanted):
    from groq import Groq
    manifest_path = out/"manifest.LOCAL.json"
    manifest = get(manifest_path)
    if manifest["fingerprint"]["text"] != TEXTS or set(manifest["clips"]) != {str(i) for i in range(1,len(TEXTS)+1)}:
        raise ValueError("Не совпадает замороженная панель из 36 WAV")
    for i in range(1,len(TEXTS)+1):
        read_wav(wav_path(out,i),manifest["clips"][str(i)]["sha256"])
    identity = dict(manifest_sha256=file_sha(manifest_path), models=MODELS, prompts=PROMPTS,
                    temperature=0., response_format="json", sdk=importlib.metadata.version("groq"))
    journal = out/"journal.LOCAL.json"
    data = get(journal) if journal.exists() else dict(identity=identity, results={})
    if data["identity"] != identity:
        raise ValueError("Изменены WAV или настройки API; нужен новый --output")
    results = data["results"]
    names = [(m,p) for m in wanted for p in PROMPTS]
    total = len(names)*len(TEXTS)

    def save_report():
        arms = defaultdict(list)
        for key, row in results.items():
            arms[key.split(":")[1]].append(row)
        paired = {}
        for m in MODELS:
            baseline = {r["id"]:r["score"] for r in arms.get(m+"-neutral",[])}
            prompted = {r["id"]:r["score"] for r in arms.get(m+"-mixed-prompt",[])}
            pairs = [(baseline[i],prompted[i]) for i in sorted(baseline.keys() & prompted.keys())]
            paired[m] = dict(n=len(pairs), exact_gains=sum(not x["exact"] and y["exact"] for x,y in pairs),
                             exact_losses=sum(x["exact"] and not y["exact"] for x,y in pairs))
        report = dict(protocol="groq-vox-synthetic-v1", identity=identity, synthetic_only=True,
                      requested_models=wanted, requested_count=total,
                      complete=all(f"{i}:{m}-{p}" in results for i in range(1,len(TEXTS)+1) for m,p in names),
                      metrics={k:metrics(v) for k,v in arms.items()}, paired=paired, records=results)
        atomic(out/"share.json", report)

    save_report()
    pending = sum(f"{i}:{m}-{p}" not in results for i in range(1,len(TEXTS)+1) for m,p in names)
    if not pending:
        print("Все выбранные запросы уже выполнены", flush=True)
        return
    key = os.environ.get("GROQ_API_KEY") or getpass("Новый Groq API key (ввод скрыт): ")
    if not key.strip():
        raise ValueError("API-ключ не задан")
    proxy = os.environ.get("AI_TUTOR_GROQ_PROXY")
    http = {}
    if proxy:
        import httpx
        http["http_client"] = httpx.Client(proxy=proxy)
    print(f"В Groq будут отправлены только синтетические WAV: {pending} оставшихся запросов.", flush=True)
    with Groq(api_key=key, timeout=30., max_retries=0, **http) as client:
        for i, text in enumerate(TEXTS,1):
            # Вращаем порядок вариантов, чтобы не измерять только прогрев первой модели.
            shift = (i-1)%len(names)
            wav = wav_path(out,i).read_bytes()
            for model,prompt in names[shift:]+names[:shift]:
                arm = model+"-"+prompt
                uid = f"{i}:{arm}"
                if uid in results:
                    continue
                row = request(client,wav,model,prompt)
                result = dict(id=i, group=group(i), expected=text, text=row["text"],
                              wall_ms=row["wall_ms"], score=score(text,CORRECTED.get(i),row))
                results[uid] = result
                atomic(journal,data)
                save_report()
                print(f"{i:02d}/{len(TEXTS)} [{arm}] {row['text']} ({row['ms']/1000:.2f} с)",flush=True)
    print("Отчёт:",out/"share.json",flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase",choices=("prepare","compare"),required=True)
    parser.add_argument("--model",choices=(*MODELS,"both"),default="large-v3")
    parser.add_argument("--voice-reference",type=Path)
    parser.add_argument("--output",type=Path,default=OUT)
    a = parser.parse_args()
    out = resolve_report_path(a.output)
    out.mkdir(parents=True,exist_ok=True)
    import fcntl
    with (out/"run.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if a.phase=="prepare":
            prepare(out,a.voice_reference)
        else:
            compare(out,list(MODELS) if a.model=="both" else [a.model])


if __name__=="__main__":
    main()
