#!/usr/bin/env python3
"""Синтетическая парная диагностика RU/EN: VoxCPM2 -> один Qwen, три промпта.

Не обучение и не независимый человеческий тест. Никаких ответов курса в ASR.
"""
import argparse
from contextlib import nullcontext
import importlib.metadata
import hashlib
import inspect
import os
from pathlib import Path
import statistics
import time
import wave

from course_qwen_runtime import (REPO, REVISION, VERSIONS, RATE,
                                MAX_GENERATION_TOKENS, supported_course_script)
from course_stt_quality import (atomic, file_sha, get, production_pcm,
                                signal_metrics, policy_rows, tokens, distance, scripts)
from qwen_language_mask import MaskSpec, install_sampler
from report_paths import REPORTS, resolve_report_path

ROOT = Path(__file__).resolve().parents[1]
OUT = REPORTS / "stt-codeswitch-v1"
TTS_REPO = "mlx-community/VoxCPM2-4bit"
PROMPTS = {
    "baseline": None,
    "pair-short": "Russian and English code-switching.",
    "pair-verbatim": "Transcribe Russian and English speech verbatim, preserving language switches.",
}
ARMS = tuple(PROMPTS)
# Все строки составлены специально для диагностики, имена вымышлены.
# corrected_en: явно нежелательное исправление грамматической ошибки.
PLAN = [
    ("en-hi", "en", "Hi!", None),
    ("en-bye", "en", "Bye!", None),
    ("en-am", "en", "Am I Alex?", None),
    ("en-iam", "en", "I am Alex.", None),
    ("en-can", "en", "Can I go?", None),
    ("en-wrong", "en", "She are happy.", "She is happy"),
    ("en-contract", "en", "I don't know.", None),
    ("en-long", "en", "I was waiting for the bus when it started raining.", None),
    ("ru-short", "ru", "Не знаю.", None),
    ("ru-question", "ru", "Как это переводится?", None),
    ("ru-repeat", "ru", "Можешь повторить чуть медленнее?", None),
    ("ru-long", "ru", "Я бы хотел разобраться в разнице между этими предложениями.", None),
    ("re-am", "ru-en", "Как переводится Am I Alex?", None),
    ("re-iam", "ru-en", "Как переводится I am Alex?", None),
    ("re-hi", "ru-en", "Можно сказать Hi?", None),
    ("re-bye", "ru-en", "Можно сказать Bye?", None),
    ("re-can", "ru-en", "Как правильно спросить Can I go?", None),
    ("re-ican", "ru-en", "Что значит I can go?", None),
    ("re-wrong", "ru-en", "Я сказал I is Alex.", "I am Alex"),
    ("re-do", "ru-en", "Я хотел сказать I don't know.", None),
    ("re-long", "ru-en", "Я не понял конец предложения I was waiting for the bus when it started raining.", None),
    ("er-am", "en-ru", "Am I Alex? Как это переводится?", None),
    ("er-iam", "en-ru", "I am Alex. Я правильно сказал?", None),
    ("er-do", "en-ru", "I don't know. Что значит последняя фраза?", None),
    ("er-wrong", "en-ru", "She are happy. Что здесь не так?", "She is happy"),
    ("er-long", "en-ru", "I've been learning English for a few months. Как сказать это проще?", None),
    ("rer-am", "ru-en-ru", "А Am I Alex так можно сказать?", None),
    ("rer-iam", "ru-en-ru", "А I am Alex так можно сказать?", None),
    ("rer-i", "ru-en-ru", "Почему I произносится так?", None),
    ("rer-amword", "ru-en-ru", "Что означает am в этом предложении?", None),
    ("rer-wrong", "ru-en-ru", "Почему He don't like it звучит странно?", "He doesn't like it"),
    ("rer-ship", "ru-en-ru", "Слово ship как правильно произносить?", None),
    ("rer-sheep", "ru-en-ru", "Слово sheep как правильно произносить?", None),
    ("rer-long", "ru-en-ru", "Если я скажу I would rather stay at home, это будет звучать естественно?", None),
    ("ere-am", "en-ru-en", "Am I Alex? Или лучше I am Alex?", None),
    ("ere-can", "en-ru-en", "Can I go? Чем отличается от I can go?", None),
    ("ere-neg", "en-ru-en", "I do know. А как сказать I don't know?", None),
    ("ere-wrong", "en-ru-en", "Yesterday I go to school, или лучше Yesterday I went to school?", "Yesterday I went to school Yesterday I went to school"),
    ("multi", "multi", "Между Hi и Hello есть разница? А Bye и See you later взаимозаменяемы?", None),
    ("multi-long", "multi", "Первый вариант I have lived here for two years, а второй I lived here for two years. В чём разница?", None),
    ("silence", "noise", "", None),
    ("quiet-noise", "noise", "", None),
]
CASES = {cid: (group, ref, corrected) for cid, group, ref, corrected in PLAN}


def versions(keys):
    return {k: importlib.metadata.version(k) for k in keys}


def language_words(text, language):
    return [w for w in tokens(text) if scripts(w) == {language}]


def pattern(text):
    runs = []
    for w in tokens(text):
        s = scripts(w)
        lang = "en" if s == {"LATIN"} else "ru" if s == {"CYRILLIC"} else "other"
        if not runs or runs[-1] != lang:
            runs.append(lang)
    return runs


def score(ref, corrected, row):
    hyp = row["output"]
    a, b = tokens(ref), tokens(hyp)
    ae, be = language_words(ref, "LATIN"), language_words(hyp, "LATIN")
    ar, br = language_words(ref, "CYRILLIC"), language_words(hyp, "CYRILLIC")
    return dict(words=len(a), edits=distance(a,b), exact=bool(a) and a==b,
                en_words=len(ae), en_edits=distance(ae,be),
                ru_words=len(ar), ru_edits=distance(ar,br),
                en_exact=bool(ae) and ae==be, pattern_exact=pattern(ref)==pattern(hyp),
                correction=bool(corrected) and ae!=be and be==tokens(corrected),
                empty=bool(a) and not bool(b), noise_output=not bool(a) and bool(row["text"] or row.get("neutral_text")),
                error=bool(row["error"]), retry=row["retry"], ms=row["ms"])


def pcm16(audio, src_rate):
    """Тот же box resampling и округление, что в Svelte transport.js."""
    import numpy as np
    src_rate = int(src_rate)
    if src_rate < RATE or len(audio) < 1:
        raise ValueError("Некорректная частота или пустой TTS")
    n = len(audio)*RATE//src_rate
    if n < 1 or n > RATE*120:
        raise ValueError("Некорректная длительность TTS")
    bounds = np.floor(np.arange(n+1, dtype=np.float64)*(src_rate/RATE)).astype(np.int64)
    prefix = np.r_[0., np.cumsum(audio, dtype=np.float64)]
    mean = (prefix[bounds[1:]]-prefix[bounds[:-1]])/np.diff(bounds)
    return np.floor(np.clip(mean,-1.,1.)*32767.+.5).astype("<i2")


def wav_path(out, cid):
    return out/"audio"/(cid+".wav")


def save_wav(path, pcm):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with wave.open(str(tmp), "wb") as w:
        w.setparams((1,2,RATE,0,"NONE","not compressed"))
        w.writeframes(pcm.tobytes())
    tmp.replace(path)


def read_wav(path, sha):
    import numpy as np
    if file_sha(path)!=sha:
        raise ValueError("Изменился WAV: "+path.name)
    with wave.open(str(path), "rb") as w:
        if (w.getnchannels(),w.getsampwidth(),w.getframerate(),w.getcomptype())!=(1,2,RATE,"NONE"):
            raise ValueError("Неожиданный формат WAV: "+path.name)
        n = w.getnframes()
        data = w.readframes(n)
    if not 0<n<=RATE*120 or len(data)!=2*n:
        raise ValueError("Некорректная длительность WAV: "+path.name)
    return np.frombuffer(data,dtype="<i2").astype(np.float32)/32768.


def sources(names):
    return {n:file_sha(ROOT/"scripts"/n) for n in names}


def voice_reference(explicit):
    if explicit:
        candidates = [explicit]
    else:
        candidates = [Path(os.environ.get("AI_TUTOR_VOX_PUCK",
                      str(Path.home()/"ai-tutor-validation/voices/puck.wav")))]
    for p in candidates:
        p = Path(p).expanduser()
        if p.is_file():
            return p
    raise FileNotFoundError("Не найден локальный референс Puck. Укажи --voice-reference /путь/к/голосу.wav")


def prepare(out, reference):
    import numpy as np
    from huggingface_hub import snapshot_download
    from voxcpm2_benchmark import render, setup
    ref = voice_reference(reference)
    path = Path(snapshot_download(TTS_REPO, local_files_only=True))
    fingerprint = dict(plan=[list(c) for c in PLAN], model=TTS_REPO, revision=path.name,
                       versions=versions(("mlx","mlx-audio")), voice_sha256=file_sha(ref),
                       steps=7, cfg=2., seed=42, code=sources(("voxcpm2_benchmark.py",)),
                       synthesis_sha256=hashlib.sha256("".join(inspect.getsource(f) for f in
                           (prepare,pcm16,save_wav,read_wav,voice_reference)).encode()).hexdigest())
    manifest = out/"manifest.LOCAL.json"
    if manifest.exists():
        state = get(manifest)
        if state["fingerprint"] != fingerprint:
            raise ValueError("Параметры TTS изменились; выбери новый --output")
    else:
        state = dict(fingerprint=fingerprint, clips={})
    clips = state["clips"]
    if not set(clips)<=set(CASES):
        raise ValueError("Неизвестные клипы в манифесте")
    for cid, data in clips.items():
        read_wav(wav_path(out,cid),data["sha256"])
    if len(clips)==len(PLAN):
        print(f"Повторно использованы {len(clips)} проверенных WAV.", flush=True)
        return
    print(f"VoxCPM2: {len(clips)}/{len(PLAN)} WAV уже готовы; генерация остальных...", flush=True)
    mx = model = None
    if any(cid not in clips and text for cid,_,text,_ in PLAN):
        # Ранее проверенный путь загрузки VoxCPM2; HF_HUB_OFFLINE
        # запрещает сеть, а snapshot_download выше подтверждает кэш.
        mx, model, _ = setup("4bit")
    for cid, group, text, _ in PLAN:
        if cid in clips:
            continue
        if group=="noise":
            raw = (np.zeros(RATE*2,dtype=np.float32) if cid=="silence" else
                   np.random.default_rng(42).normal(0,.005,RATE*2).astype(np.float32))
            pcm = pcm16(raw,RATE)
            tts = None
        else:
            raw, rate, tts = render(mx,model,text,7,ref=ref)
            pcm = pcm16(raw,rate)
            if pcm.min()==pcm.max():
                raise ValueError("TTS выдал тишину: "+cid)
        save_wav(wav_path(out,cid),pcm)
        clips[cid] = dict(sha256=file_sha(wav_path(out,cid)), seconds=len(pcm)/RATE, tts=tts)
        atomic(manifest,state)
        print(f"VoxCPM2: {len(clips)}/{len(PLAN)} | {cid} | {len(pcm)/RATE:.2f} с", flush=True)


def decode_model(path):
    import mlx.core as mx
    from mlx_audio.stt.utils import load_model
    model = load_model(str(path))
    if "system_prompt" not in inspect.signature(model.generate).parameters:
        raise RuntimeError("У Qwen нет явного system_prompt; прерываем сравнение")
    spec = MaskSpec(model._tokenizer, model._eos_token_ids())
    cache = {}

    def decode(audio, arm):
        # Только постоянный промпт режима. Никаких фраз из PLAN, ID и эталонов.
        kwargs = dict(language=None, temperature=0., top_p=1., top_k=0,
                      max_tokens=MAX_GENERATION_TOKENS, verbose=False)
        if PROMPTS[arm] is not None:
            kwargs["system_prompt"] = PROMPTS[arm]

        def attempt(masked):
            t = time.perf_counter()
            try:
                mx.random.seed(42)
                hook = install_sampler(model,mx,spec,"header-script",cache) if masked else nullcontext([])
                with hook as samplers:
                    result = model.generate(audio,**kwargs)
                text = result.text
                if not isinstance(text,str) or len(text)>16000 or "\x00" in text:
                    raise ValueError("Некорректный ответ ASR")
                lang = getattr(result,"language",None)
                row = dict(text=text.strip(),language=lang if isinstance(lang,str) else None,
                           error=None,changes=int(sum(s.header_changed for s in samplers)))
            except Exception as exc:
                row = dict(text="",language=None,error=type(exc).__name__,changes=0)
            return dict(row,ms=round((time.perf_counter()-t)*1000,3))

        neutral = attempt(False)
        retry = bool(neutral["text"] and not supported_course_script(neutral["text"]))
        masked = attempt(True) if retry else neutral
        row = policy_rows(dict(neutral=neutral,header=neutral,**{
            "header-script":masked,"header-pad":neutral,"header-pad-level":neutral
        }))["baseline"]
        row["neutral_text"] = neutral["text"]
        return row

    return decode


def compare(audio, decode, index):
    import numpy as np
    pcm, flat = production_pcm(audio)
    # Runtime: 100 мс слева/справа, flat guard; не изменяем предобработку.
    padded = np.pad(pcm,(1600,1600))
    order = ARMS[index%len(ARMS):]+ARMS[:index%len(ARMS)]
    rows = {}
    for arm in order:
        rows[arm] = (dict(text="",output="",neutral_text="",language=None,error=None,
                          changes=0,retry=0,ms=0.) if flat else decode(padded.copy(),arm))
    return rows, signal_metrics(pcm), flat


def aggregate(records):
    result = {}
    for group in ("all","mixed","en","ru","ru-en","en-ru","ru-en-ru","en-ru-en","multi","noise"):
        selected = [r for r in records if group=="all" or r["group"]==group or
                    (group=="mixed" and r["group"] not in ("en","ru","noise"))]
        if not selected:
            continue
        result[group] = {}
        for arm in ARMS:
            rows = [r["scores"][arm] for r in selected]
            speech = [s for s in rows if s["words"]]
            words = sum(s["words"] for s in rows)
            en = sum(s["en_words"] for s in rows)
            ru = sum(s["ru_words"] for s in rows)
            edits = sum(s["edits"] for s in speech)
            ee, re = sum(s["en_edits"] for s in speech), sum(s["ru_edits"] for s in speech)
            exact_gains = sum(not r["scores"]["baseline"]["exact"] and r["scores"][arm]["exact"] for r in selected)
            exact_losses = sum(r["scores"]["baseline"]["exact"] and not r["scores"][arm]["exact"] for r in selected)
            timings = sorted(s["ms"] for s in speech)
            result[group][arm] = dict(n=len(rows),speech_n=len(speech),words=words,edits=edits,
                script_wer_pct=round(100*edits/words,2) if words else None,
                en_words=en,en_edits=ee,en_wer_pct=round(100*ee/en,2) if en else None,
                ru_words=ru,ru_edits=re,ru_wer_pct=round(100*re/ru,2) if ru else None,
                **{k:sum(s[k] for s in rows) for k in ("exact","en_exact","correction","empty","noise_output","error","retry")},
                pattern_exact=sum(s["pattern_exact"] for s in speech),
                exact_gains=exact_gains,exact_losses=exact_losses,
                median_ms=round(statistics.median(timings),2) if timings else None,
                p95_ms=round(timings[(95*len(timings)+99)//100-1],2) if timings else None)
    return result


def export(out, fingerprint, records, tts):
    # Здесь только специально созданные фразы, не пользовательская речь.
    ordered = [records[cid] for cid,_,_,_ in PLAN if cid in records]
    summary = aggregate(ordered)
    complete = len(ordered)==len(PLAN)
    screen = {}
    if complete:
        mixed, all_ = summary["mixed"], summary["all"]
        for arm in ARMS[1:]:
            b,c = mixed["baseline"],mixed[arm]
            screen[arm] = dict(
                mixed_exact_gain=c["exact"]-b["exact"],
                mixed_en_edit_reduction=b["en_edits"]-c["en_edits"],
                no_new_noise_or_empty_or_correction=not any(
                    not r["scores"]["baseline"][k] and r["scores"][arm][k]
                    for r in ordered for k in ("noise_output","empty","correction")),
                no_pure_regression=all(
                    summary[g][arm]["edits"]<=summary[g]["baseline"]["edits"] and
                    summary[g][arm]["exact"]>=summary[g]["baseline"]["exact"] for g in ("en","ru")))
            s=screen[arm]
            s["worth_human_validation"] = bool(
                s["mixed_exact_gain"]>=3 and s["mixed_en_edit_reduction"]>0 and
                s["no_new_noise_or_empty_or_correction"] and s["no_pure_regression"]
                and not all_[arm]["error"])
    atomic(out/"share.json",dict(protocol="synthetic-codeswitch-v1",complete=complete,
           count=len(ordered),total=len(PLAN),prompts=PROMPTS,
           tts={k:tts[k] for k in ("model","revision","versions","steps","cfg","seed","voice_sha256")},
           qwen=fingerprint,summary=summary,exploratory_screen=screen,records=ordered,
           limits=["Сравнение с текстом сценария, а не прослушанной людьми дословной разметкой.",
                   "Один синтетический голос, без браузерного микрофона, реальных учеников или проверки акцента.",
                   "Не критерий готовности и не разрешение на изменение runtime."]))


def evaluate(out):
    from huggingface_hub import snapshot_download
    manifest = out/"manifest.LOCAL.json"
    state = get(manifest)
    if state["fingerprint"]["plan"]!=[list(c) for c in PLAN] or set(state["clips"])!=set(CASES):
        raise ValueError("Набор WAV не завершён или изменился")
    for cid, data in state["clips"].items():
        read_wav(wav_path(out,cid),data["sha256"])
    v = versions(VERSIONS)
    if v!=VERSIONS:
        raise RuntimeError("Нужны закреплённые версии Qwen: "+str(VERSIONS))
    path = Path(snapshot_download(REPO,revision=REVISION,local_files_only=True))
    if path.name!=REVISION:
        raise RuntimeError("Не совпадает ревизия Qwen")
    fingerprint = dict(model=REPO,revision=REVISION,versions=v,prompts=PROMPTS,
                       manifest_sha256=file_sha(manifest),code=sources(("course_stt_codeswitch.py",
                       "course_stt_quality.py","course_qwen_mask_audit.py","qwen_language_mask.py",
                       "course_qwen_runtime.py")))
    journal = out/"evaluation.LOCAL.json"
    if journal.exists():
        ev = get(journal)
        if ev["fingerprint"]!=fingerprint:
            raise ValueError("Параметры ASR изменились; выбери новый --output")
    else:
        ev = dict(fingerprint=fingerprint,records={})
    rows = ev["records"]
    if not set(rows)<=set(CASES):
        raise ValueError("Неизвестные записи в журнале")
    export(out,fingerprint,rows,state["fingerprint"])
    if len(rows)<len(PLAN):
        print("Загрузка Qwen один раз; VoxCPM2 уже выгружен.",flush=True)
        decode = decode_model(path)
        for i,(cid,group,ref,corrected) in enumerate(PLAN):
            if cid in rows:
                continue
            data = state["clips"][cid]
            audio = read_wav(wav_path(out,cid),data["sha256"])
            variants,signal,flat = compare(audio,decode,i)
            rows[cid] = dict(id=cid,group=group,script=ref,unwanted_correction=corrected,
                             wav_sha256=data["sha256"],signal=signal,flat=flat,variants=variants,
                             tts_generation_s=data["tts"]["generation_s"] if data["tts"] else None,
                             scores={arm:score(ref,corrected,r) for arm,r in variants.items()})
            atomic(journal,ev)
            export(out,fingerprint,rows,state["fingerprint"])
            print(f"Qwen: {len(rows)}/{len(PLAN)} | {cid}",flush=True)
    print("Готово: "+str(out/"share.json"),flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--phase",choices=("prepare","evaluate"),required=True)
    p.add_argument("--output",type=Path,default=OUT)
    p.add_argument("--voice-reference",type=Path)
    a = p.parse_args()
    out = resolve_report_path(a.output)
    out.mkdir(parents=True,exist_ok=True)
    if a.phase=="prepare":
        prepare(out,a.voice_reference)
    else:
        evaluate(out)


if __name__=="__main__":
    main()
