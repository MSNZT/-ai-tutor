#!/usr/bin/env python3
"""Standalone macOS listening benchmark. No lesson, LLM, STT or learner DB."""
import argparse
import json
import os
from pathlib import Path
import platform
import resource
import subprocess
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]
OUT = Path.home() / "ai-tutor-validation" / "tts-benchmark"
MODELS = {
    "supertonic": ("Supertonic M1", None),
    "voxcpm2": ("VoxCPM2 8-bit", "mlx-community/VoxCPM2-8bit"),
    "audio8": ("Audio8 Realistic", "mlx-community/Audio8-TTS-Realistic-0.6b-bf16"),
    "chatterbox": ("Chatterbox multilingual V3", "mlx-community/chatterbox-multilingual-v3"),
    "cosyvoice": ("CosyVoice 3 8-bit", "mlx-community/Fun-CosyVoice3-0.5B-2512-8bit"),
}
BLOCKS = [
    ("01-ru", "ru", "Привет! Рад тебя видеть. Как твоё самочувствие сегодня? Прежде чем мы начнём, давай немного познакомимся. Не переживай, если что-то не получается с первого раза. Мы будем двигаться постепенно, чтобы тебе было комфортно. Главное — понять, почему мы говорим именно так."),
    ("02-en", "en", "Hey! It's really nice to see you again. How are you doing today? Let's start with something simple. Imagine you're meeting someone for the first time. What would you say? Take your time. There's no need to rush. You're doing great!"),
    ("03-mixed", "mixed", "Сегодня мы научимся здороваться по-английски. Слово Hello означает «привет», а Good morning — «доброе утро». Послушай: Hi, my name is Alex. Теперь попробуй самостоятельно. Отлично! А теперь скажи: Nice to meet you. Обрати внимание на произношение слова meet. Слышишь разницу между ship и sheep?"),
    ("04-grammar", "mixed", "Хороший вопрос! Давай разберёмся. I означает «я», а I'm — это сокращение от I am. Например: I'm happy. Мы начнём с того места, где остановились. Обрати внимание: правильно говорить «позвонить», «звонит» и «облегчить». Теперь послушай английские слова: think, this, three, world, comfortable, water. А теперь целое предложение: I thought it was Thursday."),
    ("05-conversation", "mixed", "Подожди, кажется, я понял, в чём проблема. Давай попробуем ещё раз. Don't worry, you've got this! Кстати, в обычном разговоре носители часто говорят gonna вместо going to и wanna вместо want to. Например: I'm gonna grab a coffee. Звучит естественно, правда? Great job! На сегодня достаточно. See you next time!"),
]
REF_TEXT = "Hello! It's nice to meet you. I'm here to help you learn English at a comfortable pace. Let's take our time and enjoy the conversation."

def write_json(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)

def play(path):
    subprocess.run(["/usr/bin/afplay", str(path)], check=True)

def announce(name):
    print("\n=== " + name + " ===", flush=True)
    subprocess.run(["/usr/bin/say", name], check=False)

def voice_import(root):
    sys.path.insert(0, str(root / "src"))
    os.environ["AI_TUTOR_HOME"] = str(root)

def baseline_engine(root, voice, speed, pause):
    # Reuse the pinned actual speech path without LocalVoiceIO.__init__,
    # which would create microphone/STT objects. Only the player is replaced.
    from collections import OrderedDict
    from types import SimpleNamespace
    import numpy as np
    from ai_tutor.inference.supertonic_tts import SupertonicTTS
    from ai_tutor.tutor.voice_learning import LocalVoiceIO
    class Collector:
        def __init__(self):
            self.frames = 0
            self.rate = None
            self.first_write_at = None
            self.underflows = 0
            self.worker = None
            self.chunks = []
        def push(self, audio, rate):
            if self.rate is not None and rate != self.rate:
                raise ValueError("Sample rate changed")
            self.rate = rate
            x = np.asarray(audio, dtype=np.float32).reshape(-1).copy()
            if self.first_write_at is None:
                self.first_write_at = time.perf_counter()
            self.frames += len(x)
            self.chunks.append(x)
        def finish(self): pass
        def close(self): pass
    backend = SupertonicTTS(voice)
    backend.set_speed(speed)
    state = SimpleNamespace(tts=backend, speed=speed, switch_pause=pause,
                            _blocked_player=None, _audio_cache=OrderedDict())
    def render(text, lang):
        player = Collector()
        state.player_factory = lambda: player
        LocalVoiceIO.speak_many(state, [text])
        return np.concatenate(player.chunks), player.rate, {
            "first_generated_s": state.last_voice_metrics.get("first_generated_s"),
            "mode": "actual app segmentation and TTS, offline collector",
        }
    return render

def alternative_engine(key, reference, ref_text):
    import numpy as np
    import mlx.core as mx
    from mlx_audio.tts.utils import load_model
    model = load_model(MODELS[key][1])
    def render(text, lang):
        mx.random.seed(42)
        if key == "chatterbox" and lang == "mixed":
            from ai_tutor.audio.speech_plan import speech_parts
            from ai_tutor.audio.processing import prepare_text
            parts = [(p.text, p.language, p.pause_before)
                     for p in speech_parts(prepare_text(text), "en", switch_pause=.05, vocative_pause=.16)]
        else:
            parts = [(text, lang, 0)]
        chunks, rate, first = [], None, None
        start = time.perf_counter()
        for fragment, language, pause in parts:
            if not any(c.isalnum() for c in fragment):
                continue
            opts = {"text": fragment}
            if key == "voxcpm2":
                opts.update(ref_audio=str(reference), inference_timesteps=7, cfg_value=2.0)
                if ref_text: opts["ref_text"] = ref_text
            elif key == "audio8":
                opts.update(temperature=.7, top_p=.9, top_k=50)
                if ref_text: opts.update(ref_audio=str(reference), ref_text=ref_text)
            elif key == "chatterbox":
                opts.update(ref_audio=str(reference), lang_code=language)
            elif key == "cosyvoice":
                opts["ref_audio"] = str(reference)
                if ref_text: opts["ref_text"] = ref_text
            if chunks and pause:
                chunks.append(np.zeros(round(rate * pause), dtype=np.float32))
            count = 0
            for result in model.generate(**opts):
                x = np.asarray(result.audio, dtype=np.float32).reshape(-1).copy()
                if not x.size: continue
                if rate is not None and rate != result.sample_rate:
                    raise ValueError("Sample rate changed")
                rate = result.sample_rate
                if first is None: first = time.perf_counter() - start
                chunks.append(x)
                count += 1
            if not count: raise ValueError("No audio returned")
        if not chunks: raise ValueError("No audio returned")
        return np.concatenate(chunks), rate, {
            "first_result_s": first,
            "mode": "segmented language codes" if key == "chatterbox" else "native text",
            "reference": "default voice (no exact transcript)" if key == "audio8" and not ref_text else str(reference),
        }
    return render

def worker(a):
    import numpy as np
    import soundfile as sf
    voice_import(a.voice_root)
    name = a.models[0]
    directory = a.output / "audio" / name
    directory.mkdir(parents=True, exist_ok=True)
    report = {"model": MODELS[name][1] or "local Supertonic", "name": name,
              "reference": str(a.reference) if a.reference else None, "blocks": []}
    report_file = directory / "metrics.json"
    try:
        from importlib.metadata import version
        for package in ("mlx", "mlx-audio", "mlx-audio-plus", "supertonic"):
            try: report[package] = version(package)
            except Exception: pass
        start = time.perf_counter()
        render = (baseline_engine(a.voice_root, a.voice, a.speed, a.switch_pause) if name == "supertonic"
                  else alternative_engine(name, a.reference, a.ref_text))
        report["init_s"] = time.perf_counter() - start
        # The baseline initializer may be lazy. init_s is not a cold TTFA.
        for block, lang, text in BLOCKS:
            if a.block and block != a.block: continue
            print(f"{name}: {block}", flush=True)
            row = {"block": block}
            report["blocks"].append(row)
            try:
                start = time.perf_counter()
                audio, rate, extra = render(text, lang)
                elapsed = time.perf_counter() - start
                if not np.all(np.isfinite(audio)) or not audio.size or not rate:
                    raise ValueError("Invalid audio")
                peak = float(np.max(np.abs(audio)))
                if peak == 0: raise ValueError("Silent output")
                rms = float(np.sqrt(np.mean(audio.astype(np.float64)**2)))
                raw = directory / (block + "-raw.wav")
                sf.write(raw, audio, rate, subtype="FLOAT")
                # Simple RMS matching for listening only; preserve raw audio.
                gain = min(.063 / max(rms, 1e-8), .95 / peak)
                path = directory / (block + ".wav")
                sf.write(path, audio * gain, rate, subtype="PCM_16")
                duration = len(audio) / rate
                row.update(extra, status="ok", generation_s=elapsed, duration_s=duration,
                           rtf=elapsed/duration, rms=rms, peak=peak, listening_gain=gain,
                           rate=rate)
                write_json(report_file, report)
                if not a.no_play:
                    play(path)
                    time.sleep(1)
            except Exception as exc:
                row.update(status="error", error=str(exc))
                traceback.print_exc()
                write_json(report_file, report)
        report["status"] = "ok" if all(r.get("status") == "ok" for r in report["blocks"]) else "partial"
    except Exception as exc:
        report.update(status="error", error=str(exc))
        traceback.print_exc()
    finally:
        report["peak_rss_bytes"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        try:
            import mlx.core as mx
            report["mlx_peak_bytes"] = mx.get_peak_memory()
        except Exception: pass
        write_json(report_file, report)
    return 0 if report["status"] == "ok" else 1

def ensure_env(base_python, path, package):
    python = path / "bin" / "python"
    marker = path / ".benchmark-ready-v1"
    if not python.is_file():
        subprocess.run([str(base_python), "-m", "venv", str(path)], check=True)
    if not marker.is_file():
        subprocess.run([str(python), "-m", "pip", "install", "--upgrade", "pip"], check=True)
        subprocess.run([str(python), "-m", "pip", "install", package, "soundfile"], check=True)
        marker.touch()
    return python

def get_reference(a):
    if a.reference:
        if not a.reference.is_file(): raise FileNotFoundError(a.reference)
        return a.reference, a.ref_text
    # Prefer the existing synthetic Daniel clip. Never invent its transcript.
    for candidate in (a.voice_root / "voices/daniel.wav", a.voice_root / "resources/voices/daniel.wav",
                      ROOT / "voices/daniel.wav", ROOT / "resources/voices/daniel.wav"):
        if candidate.is_file():
            sidecar = candidate.with_suffix(".txt")
            return candidate, a.ref_text or (sidecar.read_text(encoding="utf-8").strip() if sidecar.is_file() else None)
    # Fallback is deliberately identified as a different synthetic reference.
    ref = a.output / "reference-alex.wav"
    aiff = a.output / "reference-alex.aiff"
    subprocess.run(["/usr/bin/say", "-v", "Alex", "-o", str(aiff), REF_TEXT], check=True)
    subprocess.run(["/usr/bin/afconvert", "-f", "WAVE", "-d", "LEI16@24000", str(aiff), str(ref)], check=True)
    return ref, REF_TEXT

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--voice-root", type=Path, default=Path(os.environ.get("AI_TUTOR_VOICE_ROOT", str(ROOT))))
    p.add_argument("--output", type=Path, default=OUT)
    p.add_argument("--models", nargs="+", choices=list(MODELS), default=list(MODELS))
    p.add_argument("--block", choices=[b[0] for b in BLOCKS])
    p.add_argument("--voice", default="M1")
    p.add_argument("--speed", type=float, default=.95)
    p.add_argument("--switch-pause", type=float, default=.05)
    p.add_argument("--reference", type=Path)
    p.add_argument("--ref-text")
    p.add_argument("--no-play", action="store_true")
    p.add_argument("--play-only", action="store_true")
    p.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    a = p.parse_args()
    a.voice_root = a.voice_root.expanduser().resolve()
    a.output = a.output.expanduser().resolve()
    if a.reference: a.reference = a.reference.expanduser().resolve()
    if a.worker: return worker(a)
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        p.error("Requires macOS Apple Silicon")
    if a.output.is_relative_to(ROOT) or a.output.is_relative_to(a.voice_root):
        p.error("Choose output outside both repositories")
    if a.play_only:
        found = False
        for name in a.models:
            paths = [a.output/"audio"/name/(b+".wav") for b,_,_ in BLOCKS if not a.block or b == a.block]
            paths = [x for x in paths if x.is_file()]
            if not paths: continue
            found = True
            announce(MODELS[name][0])
            for path in paths: play(path); time.sleep(1)
            time.sleep(3)
        return 0 if found else 1
    base = a.voice_root / ".venv/bin/python"
    if not base.is_file(): p.error("Voice checkout .venv not found: " + str(base))
    a.output.mkdir(parents=True, exist_ok=True)
    write_json(a.output/"texts.json", BLOCKS)
    summary = {"models": {}, "voice": a.voice, "speed": a.speed, "switch_pause": a.switch_pause}
    reference, transcript = None, None
    for name in a.models:
        try:
            if not a.no_play: announce(MODELS[name][0])
            if name == "supertonic":
                python = base
            else:
                if reference is None:
                    reference, transcript = get_reference(a)
                    print("Reference:", reference, "Exact transcript:", bool(transcript), flush=True)
                if name == "cosyvoice":
                    python = ensure_env(base, a.output/".venv-cosy", "mlx-audio-plus")
                else:
                    python = ensure_env(base, a.output/".venv-mlx", "mlx-audio[tts]>=0.4.7")
            cmd = [str(python), "-u", str(Path(__file__).resolve()), "--worker", "--models", name,
                   "--voice-root", str(a.voice_root), "--output", str(a.output), "--voice", a.voice,
                   "--speed", str(a.speed), "--switch-pause", str(a.switch_pause)]
            if a.block: cmd += ["--block", a.block]
            if a.no_play: cmd += ["--no-play"]
            if reference: cmd += ["--reference", str(reference)]
            if transcript: cmd += ["--ref-text", transcript]
            env = dict(os.environ)
            if name != "supertonic":
                env.pop("HF_HUB_OFFLINE", None)
                env.pop("TRANSFORMERS_OFFLINE", None)
            log = a.output / (name + ".log")
            with log.open("w", encoding="utf-8") as f:
                proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        text=True, bufsize=1, env=env)
                try:
                    for line in proc.stdout:
                        print(line, end="", flush=True)
                        f.write(line); f.flush()
                    code = proc.wait()
                except KeyboardInterrupt:
                    if proc.poll() is None: proc.terminate()
                    proc.wait()
                    raise
            summary["models"][name] = {"exit_code": code, "log": log.name}
        except Exception as exc:
            summary["models"][name] = {"error": str(exc)}
            print(name, "failed:", exc, flush=True)
        finally:
            write_json(a.output/"benchmark.json", summary)
        if not a.no_play: time.sleep(3)
    print("Results:", a.output)
    return 0 if all(v.get("exit_code") == 0 for v in summary["models"].values()) else 1

if __name__ == "__main__":
    try: raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nStopped; completed audio and logs are retained.", file=sys.stderr)
        raise SystemExit(130)
