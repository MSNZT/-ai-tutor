#!/usr/bin/env bash
# Никаких моделей, TTS, API LLM и обучения.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PYTHON="${AI_TUTOR_QWEN_PYTHON:-}"
if [[ -z "$PYTHON" ]]; then
  for candidate in "$ROOT/.venv-qwen/bin/python" "$HOME/ai-tutor-validation/stt-bench/envs/mlx-audio/bin/python" "$ROOT/.venv/bin/python"; do
    if [[ -x "$candidate" ]]; then PYTHON="$candidate"; break; fi
  done
fi
if [[ -z "$PYTHON" || ! -x "$PYTHON" ]]; then
  echo "Не найдено окружение Python с huggingface_hub" >&2; exit 1
fi
cd "$ROOT"
umask 077
export HF_HUB_DISABLE_TELEMETRY=1
if [[ "${1:-}" == "scan" || "${1:-}" == "prepare" ]]; then
  unset HF_HUB_OFFLINE
fi
if [[ "${1:-}" == "prepare" ]]; then
  command -v ffmpeg >/dev/null || { echo "Для PCM нужен ffmpeg" >&2; exit 1; }
fi
exec "$PYTHON" -u scripts/course_stt_yodas_review.py "$@"
