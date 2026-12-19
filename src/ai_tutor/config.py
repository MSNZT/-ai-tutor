from dataclasses import dataclass, field
from pathlib import Path
import os

MODELS = {
    "gemma-optiq": "mlx-community/gemma-4-12B-it-qat-OptiQ-4bit",
    "aya-expanse": "mlx-community/aya-expanse-8b-4bit-mlx",
    "qwen-8b": "Qwen/Qwen3-8B-MLX-4bit",
    "qwen35-9b": "mlx-community/Qwen3.5-9B-4bit",
    "qwen35-9b-q6": "mlx-community/Qwen3.5-9B-6bit",
    "gemma-12b-q4": "mlx-community/gemma-4-12B-it-4bit",
    "ministral-8b": "mlx-community/Ministral-3-8B-Instruct-2512-4bit",
    "ministral-14b": "mlx-community/Ministral-3-14B-Instruct-2512-4bit",
    "mimo-9b": "mlx-community/MiMo-V2.6-Distill-Qwen-9B-OptiQ-4bit",
}
TTS_MODEL = "mlx-community/VoxCPM2-4bit"
STT_MODEL = "mlx-community/whisper-turbo"
LANGUAGES = {"en": "English", "es": "Spanish"}
LEVELS = ("A0", "A1", "A2", "B1", "B2", "C1", "C2")
ROOT = Path(os.environ.get("AI_TUTOR_HOME", Path(__file__).resolve().parents[2])).resolve()

@dataclass(frozen=True)
class Config:
    model: str = "gemma-12b-q4"
    provider: str = "local"
    deepseek_model: str = "deepseek-flash"
    deepseek_api_key: str | None = field(default=None, repr=False, compare=False)
    deepseek_budget_usd: str = "1.00"
    context_tokens: int = 4096
    max_tokens: int = 384
    cache_bytes: int = 1024 ** 3
    prefix_cache_tokens: int | None = None
    startup_memory_batches: int = 1
    steps: int = 7
    cfg: float = 2.0
    db: Path = ROOT / "data/tutor.db"
    voices: Path = ROOT / "resources/voices"
    vad: Path = ROOT / "resources/models/silero_vad.onnx"
    knowledge: Path = ROOT / "resources/knowledge"
    compile_tts: bool = True
    reference_cache: bool = True
    tts_model: str = TTS_MODEL
    tts_backend: str = 'vox'
    tts_voice: str | None = None
    tts_switch_pause: float = .32
    stt_backend: str = 'whisper'
