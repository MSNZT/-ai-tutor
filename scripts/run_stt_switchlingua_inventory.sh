#!/usr/bin/env bash
# Только метаданные gated-корпуса; не запускает ASR/обучение.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PYTHON="${AI_TUTOR_QWEN_PYTHON:-}"
if [[ -z "$PYTHON" ]]; then
  for candidate in "$ROOT/.venv-whisper/bin/python" "$ROOT/.venv-qwen/bin/python" "$HOME/ai-tutor-validation/stt-bench/envs/mlx-audio/bin/python"; do
    if [[ -x "$candidate" ]]; then PYTHON="$candidate"; break; fi
  done
fi
if [[ -z "$PYTHON" || ! -x "$PYTHON" ]]; then
  echo "Не найдено существующее окружение с huggingface_hub" >&2
  exit 1
fi
cd "$ROOT"
umask 077
# Для gated dataset нужен собственный локальный HF-токен, не сбрасываем его.
unset DEEPSEEK_API_KEY HF_HUB_OFFLINE TRANSFORMERS_OFFLINE
export HF_HUB_DISABLE_TELEMETRY=1
exec "$PYTHON" -u scripts/course_stt_switchlingua_inventory.py "$@"
