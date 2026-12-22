#!/usr/bin/env bash
# Используем уже установленное Qwen-окружение; не меняем версии и не запускаем runtime.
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
  echo "Qwen-окружение не найдено. Укажи AI_TUTOR_QWEN_PYTHON=/путь/к/python (существующее окружение с MLX)." >&2
  exit 1
fi
if ! "$PY" -c 'from importlib.metadata import version; print("MLX", version("mlx"), "MLX-Audio", version("mlx-audio"))'; then
  echo "В выбранном окружении нет MLX/MLX-Audio. Автоматически зависимости не устанавливаем." >&2
  exit 1
fi
exec "$PY" "$ROOT/scripts/qwen_tts_audition.py" "$@"
