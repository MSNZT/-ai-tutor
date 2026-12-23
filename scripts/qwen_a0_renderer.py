"""Local Qwen Base renderer for private A0 candidates, not a live tutor adapter."""
from hashlib import sha256 as hash_bytes
from importlib.metadata import version
import json
from pathlib import Path
import re

from course.audio_assets import inspect_wave
from qwen_tts_audition import MODELS,REFERENCE,MAX_TOKENS,CASES,reference_from_design,load_local_model,generate,sha256

REQUIRED_ENGLISH=frozenset(("en_phrase","en_homograph","en_contrasts","en_spelling","en_numbers"))
LICENSE_NOTE=("Local Qwen3-TTS Base on original synthetic Clear reference; "
              "model, reference and intended usage rights require human review.")


def comparison_spec(design_dir,comparison_dir):
    """Use a successful local comparison on the exact selected Clear reference.

    Only explicit offline candidate generation is authorized here. Do not select
    the faster model automatically, or treat a generated comparison as approval.
    """
    reference=reference_from_design(design_dir,"clear")
    inspect_wave(reference[0])
    path=Path(comparison_dir).resolve()/"report.json"
    raw=path.read_bytes()
    report=json.loads(raw)
    model=report.get("model")
    revision=report.get("revision")
    seed=report.get("seed")
    expected={"candidate":"clear","sha256":reference[2],"text":REFERENCE}
    if (report.get("schema_version")!=1 or report.get("mode")!="compare"
            or report.get("status")!="generated"
            or model not in (MODELS["0.6b"],MODELS["1.7b"])
            or not isinstance(revision,str) or not re.fullmatch(r"[a-f0-9]{40}",revision)
            or report.get("reference")!=expected
            or type(seed) is not int or not 0<=seed<2**31-100
            or report.get("max_tokens")!=MAX_TOKENS
            or not isinstance(report.get("results"),list)):
        raise ValueError("Нужен успешный отчёт compare на исходном clear и закреплённой Base-ревизии")
    rows={}
    directory=path.parent
    for row in report["results"]:
        if not isinstance(row,dict) or not isinstance(row.get("id"),str) or row["id"] in rows:
            raise ValueError("Повреждён отчёт compare")
        rows[row["id"]]=row
    if report.get("case_count")!=len(rows) or report.get("generated_count")!=len(rows):
        raise ValueError("Неполный отчёт сравнения")
    if not REQUIRED_ENGLISH<=set(rows):
        raise ValueError("В сравнении нужны en_phrase, en_homograph, en_contrasts, en_spelling и en_numbers")
    rates=set()
    expected_cases={cid:(lang,text,speed) for cid,lang,text,speed in CASES}
    for cid in REQUIRED_ENGLISH:
        row=rows[cid]
        filename=cid+".wav"
        wav=directory/filename
        rate=row.get("sample_rate")
        if (row.get("status")!="generated" or row.get("file")!=filename
                or (row.get("language"),row.get("text"),row.get("requested_speed"))!=expected_cases[cid]
                or type(rate) is not int or not 16000<=rate<=48000
                or not wav.resolve().is_relative_to(directory) or not wav.is_file()
                or sha256(wav)!=row.get("sha256")):
            raise ValueError("Отсутствует неизменённый образец сравнения: "+cid)
        if inspect_wave(wav)["sample_rate"]!=rate:
            raise ValueError("Частота WAV отличается от отчёта: "+cid)
        rates.add(rate)
    if len(rates)!=1:
        raise ValueError("Разная частота английских образцов")
    if not all(isinstance(report.get(k),str) and report[k].strip() for k in ("mlx","mlx_audio")):
        raise ValueError("Не закреплены версии MLX")
    return {"reference":reference,"model":model,"revision":revision,"rate":rates.pop(),
            "seed":seed,"mlx":report["mlx"],"mlx_audio":report["mlx_audio"],
            "comparison_sha256":hash_bytes(raw).hexdigest()}


class QwenRenderer:
    def __init__(self,design_dir,comparison_dir):
        spec=comparison_spec(design_dir,comparison_dir)
        if version("mlx")!=spec["mlx"] or version("mlx-audio")!=spec["mlx_audio"]:
            raise ValueError("Окружение MLX отличается от выбранного сравнения")
        self.spec=spec
        self.rate=spec["rate"]
        metadata={}
        self.model,self.mx,self.np=load_local_model(spec["model"],spec["revision"],False,metadata)
        if metadata["revision"]!=spec["revision"]:
            raise ValueError("Не совпала закреплённая локальная ревизия Qwen")

    def voices(self,job):
        # All current A0 jobs have one speaker. Never reuse one reference for
        # two roles if a future course introduces a multi-speaker clip.
        speakers={s["speaker"] for s in job["segments"]}
        if speakers!={"A"}:
            raise ValueError("Для нескольких ролей требуются разные утверждаемые эталоны")
        return {"A":{"name":"clear","sha256":self.spec["reference"][2]}}

    def recipe_fields(self,job):
        spec=self.spec
        # The same literal in different authored clips must not reuse the
        # exact randomized realization. Record the deterministic seed policy.
        seed_bytes=hash_bytes((str(spec["seed"])+":"+job["clip_id"]).encode("utf-8")).digest()
        self.job_seed=int.from_bytes(seed_bytes[:4],"big")%(2**31-100)
        self.part_index=0
        return {"model":spec["model"],"revision":spec["revision"],
                "settings":{"language":"English","speed":1.0,"stream":False,
                    "base_seed":spec["seed"],"seed":self.job_seed,
                    "seed_strategy":"sha256(base_seed:clip_id), increment_per_part_v1","max_tokens":MAX_TOKENS,
                    "mlx":spec["mlx"],"mlx_audio":spec["mlx_audio"],
                    "comparison_sha256":spec["comparison_sha256"],
                    "reference_text_sha256":hash_bytes(
                        spec["reference"][1].encode("utf-8")).hexdigest(),
                    "directions_not_supported_by_engine":True},
                "license_note":LICENSE_NOTE}

    def __call__(self,text,voice,rate):
        spec=self.spec
        if voice!="clear" or rate!=self.rate or sha256(spec["reference"][0])!=spec["reference"][2]:
            raise ValueError("Изменился эталон Clear, роль или частота")
        seed=self.job_seed+self.part_index
        self.part_index+=1
        pcm,actual_rate,metrics=generate(self.model,self.mx,self.np,text=text,language="English",
            speed=1.0,stream=False,interval=.32,seed=seed,reference=spec["reference"])
        if (actual_rate!=rate or not pcm or len(pcm)%2 or len(pcm)>120*rate
                or metrics["clipped_fraction"]>.001):
            raise ValueError("Некорректный PCM Qwen: частота, длительность или клиппинг")
        return pcm
