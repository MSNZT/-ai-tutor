
import re

from pathlib import Path
from time import perf_counter
from uuid import uuid4

import mlx.core as mx
import numpy as np

from ..config import TTS_MODEL
from ..audio.processing import prepare_text, pcm16, save_wav


ENGLISH_STYLE = (
    "Speak in natural native English with a warm conversational tone, "
    "clear consonants, natural rhythm and complete word endings. "
    "Say the text once, without additions."
)

MIXED_STYLE = (
    "Speak clearly at a relaxed conversational pace."
)


class TextToSpeech:
    def __init__(
        self,
        config,
        voice="daniel",
        debug_dir=None,
        warmup=True,
    ):
        from mlx_audio.tts.utils import load_model
        self.config = config
        self.model_id = getattr(config, 'tts_model', TTS_MODEL)
        self.steps = config.steps
        self.cfg_value = config.cfg
        self.voices_dir = config.voices

        self.reference = None
        self.model = None

        self._reference_key = None
        self._reference_features = None
        self._original_encode = None

        self._debug_counter = 0
        self._debug_run = uuid4().hex[:8]

        self.debug_dir = (
            Path(debug_dir) if debug_dir else None
        )

        self.set_voice(voice)

        print(f"Loading TTS: {self.model_id}")

        start = perf_counter()

        self.model = load_model(self.model_id)

        print(
            f"TTS loaded: "
            f"{perf_counter() - start:.3f} с"
        )

        if config.reference_cache:
            self._install_reference_cache()
        if config.compile_tts:
            self._compile_diffusion()

        print(f"TTS voice: {self.voice}")
        print(f"TTS steps: {self.steps}")

        if warmup:
            self.warmup()

    def _install_reference_cache(self):
        original = getattr(
            self.model,
            "_encode_wav",
            None,
        )

        if original is None:
            print("TTS reference cache: unavailable")
            return

        self._original_encode = original

        def cached_encode(
            audio_input,
            *args,
            **kwargs,
        ):
            cacheable = (
                isinstance(audio_input, str)
                and audio_input == str(self.reference)
                and not args
                and kwargs.get(
                    "padding_mode", "right"
                ) == "right"
                and not kwargs.get(
                    "trim_silence_vad", False
                )
                and set(kwargs) <= {
                    "padding_mode",
                    "trim_silence_vad",
                }
            )

            if cacheable:
                return self._get_reference_features()

            return original(
                audio_input,
                *args,
                **kwargs,
            )

        # Меняем только метод текущего
        # экземпляра модели.
        object.__setattr__(
            self.model,
            "_encode_wav",
            cached_encode,
        )

        try:
            self._get_reference_features()
        except Exception as exc:
            object.__setattr__(self.model, "_encode_wav", original)
            self._original_encode = None
            self._reference_features = None
            print(f"TTS reference cache disabled: {exc}")
            return

        print("TTS reference cache: enabled")

    def _get_reference_features(self):
        stat = self.reference.stat()

        key = (
            str(self.reference),
            stat.st_mtime_ns,
            stat.st_size,
        )

        if (
            key == self._reference_key
            and self._reference_features is not None
        ):
            return self._reference_features

        start = perf_counter()

        features = self._original_encode(
            str(self.reference),
            padding_mode="right",
        )

        # MLX использует ленивые вычисления.
        # Принудительно материализуем результат.
        mx.eval(features)

        self._reference_features = features
        self._reference_key = key

        print(
            f"Reference encoded: "
            f"{perf_counter() - start:.3f} с"
        )

        print(
            f"Reference features: "
            f"{features.nbytes / 1024:.1f} KiB"
        )

        return features

    def _compile_diffusion(self):
        decoder = getattr(
            self.model,
            "feat_decoder",
            None,
        )

        estimator = getattr(
            decoder,
            "estimator",
            None,
        )

        if estimator is None:
            print("TTS compilation: unavailable")
            return

        if getattr(self.model, "_compiled", False):
            print("TTS compilation: already enabled")
            return

        try:
            decoder.estimator = mx.compile(estimator)
        except Exception as exc:
            print(f"TTS compilation unavailable: {exc}")
            return

        print("TTS diffusion compilation: enabled")

    def warmup(self):
        print("Warming up TTS...")

        start = perf_counter()

        for _audio, _rate in self.stream(
            "Привет! Сегодня начнём занятие.",
            language="ru",
            debug=False,
        ):
            pass

        print(
            f"TTS warmup: "
            f"{perf_counter() - start:.3f} с"
        )

    def available_voices(self):
        return sorted(
            path.stem
            for path in self.voices_dir.glob("*.wav")
        )

    def set_voice(self, voice):
        if not re.fullmatch(r"[\w-]+", voice):
            raise ValueError("Invalid voice name")

        reference = self.voices_dir / f"{voice}.wav"

        if not reference.is_file():
            raise FileNotFoundError(
                f"Voice not found: {reference}"
            )

        self.voice = voice
        self.reference = reference

        self._reference_features = None
        self._reference_key = None

        if self._original_encode is not None:
            self._get_reference_features()

    prepare_text = staticmethod(prepare_text)

    @staticmethod
    def get_instruction(text, language):
        if language == "en":
            return ENGLISH_STYLE
        if language == "ru":
            return "Speak natural native Russian, warmly and clearly. Say the supplied text once."

        has_cyrillic = bool(
            re.search(r"[А-Яа-яЁё]", text)
        )

        has_latin = bool(
            re.search(
                r"[A-Za-zÀ-ÖØ-öø-ÿ]",
                text,
            )
        )

        if has_cyrillic and has_latin:
            return MIXED_STYLE

        if language == "auto" and has_latin:
            return MIXED_STYLE

        return None

    def _save_debug(
        self,
        text,
        audio,
        sample_rate,
    ):
        if self.debug_dir is None:
            return

        self.debug_dir.mkdir(
            parents=True,
            exist_ok=True,
        )

        self._debug_counter += 1

        name = f"{self._debug_run}_block_{self._debug_counter:04d}"

        text_path = self.debug_dir / f"{name}.txt"
        audio_path = self.debug_dir / f"{name}.wav"

        text_path.write_text(
            text,
            encoding="utf-8",
        )

        save_wav(audio_path, pcm16(audio), sample_rate)

    def stream(
        self,
        text,
        language="auto",
        debug=True,
    ):
        text = self.prepare_text(text)

        if not text:
            return

        instruction = self.get_instruction(
            text,
            language,
        )

        options = {
            "text": text,
            "ref_audio": str(self.reference),
            "inference_timesteps": self.steps,
            "cfg_value": self.cfg_value,
        }

        if instruction:
            options["instruct"] = instruction

        for result in self.model.generate(**options):
            audio = np.asarray(
                result.audio,
                dtype=np.float32,
            ).reshape(-1).copy()

            if not audio.size:
                continue

            if not np.all(np.isfinite(audio)):
                raise ValueError(
                    "TTS generated invalid audio"
                )

            if debug:
                self._save_debug(
                    text,
                    audio,
                    result.sample_rate,
                )

            yield audio, result.sample_rate

