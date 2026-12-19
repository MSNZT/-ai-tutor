#!/usr/bin/env bash
# Один новый checkpoint в отдельном окружении. Основной STT не трогаем.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
umask 077
unset DEEPSEEK_API_KEY HF_TOKEN HUGGING_FACE_HUB_TOKEN HF_HUB_OFFLINE TRANSFORMERS_OFFLINE PYTHONPATH
export HF_HUB_DISABLE_TELEMETRY=1 HF_HUB_DISABLE_IMPLICIT_TOKEN=1
if [[ "$(uname -s)" != Darwin || "$(uname -m)" != arm64 ]]; then
  echo "Стенд рассчитан на Apple Silicon с нативным arm64 Python." >&2; exit 1
fi
command -v uv >/dev/null || { echo "Нужен uv." >&2; exit 1; }
ENV="$HOME/ai-tutor-validation/stt-bench/envs/nemotron-unified-v1"
if [[ ! -x "$ENV/bin/python" ]]; then
  mkdir -p "$(dirname "$ENV")"
  uv venv --python 3.12 "$ENV"
fi
PY="$ENV/bin/python"
if ! "$PY" -c 'from importlib.metadata import version; assert version("mlx") == "0.32.5" and version("mlx-audio") == "0.6.12"' 2>/dev/null; then
  uv pip install --python "$PY" 'mlx==0.32.5' 'mlx-audio[stt]==0.6.12'
fi
exec "$PY" -u "$ROOT/scripts/course_stt_nemotron.py" "$@"
