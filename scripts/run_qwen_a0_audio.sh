#!/usr/bin/env bash
# Локальная генерация A0 WAV на выбранной Qwen Base, без новых установок.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
PY="${AI_TUTOR_QWEN_PYTHON:-}"
if [[ -z "$PY" ]]; then
  for candidate in "$ROOT/.venv-qwen/bin/python" "$HOME/ai-tutor-validation/stt-bench/envs/mlx-audio/bin/python"; do
    if [[ -x "$candidate" ]]; then PY="$candidate"; break; fi
  done
fi
if [[ -z "$PY" || ! -x "$PY" ]]; then
  echo "Укажи существующее окружение MLX: AI_TUTOR_QWEN_PYTHON=/путь/к/python" >&2
  exit 1
fi
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
exec "$PY" "$ROOT/scripts/render_a0_audio.py" --backend qwen "$@"
