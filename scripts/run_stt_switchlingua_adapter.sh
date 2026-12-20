#!/usr/bin/env bash
# Исследовательский LoRA, не подключается к runtime.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PYTHON="${AI_TUTOR_QWEN_PYTHON:-}"
if [[ -z "$PYTHON" ]]; then
  for candidate in "$ROOT/.venv-qwen/bin/python" "$HOME/ai-tutor-validation/stt-bench/envs/mlx-audio/bin/python"; do
    if [[ -x "$candidate" ]]; then PYTHON="$candidate"; break; fi
  done
fi
if [[ -z "$PYTHON" || ! -x "$PYTHON" ]]; then
  echo "Не найдено закреплённое окружение Qwen" >&2; exit 1
fi
cd "$ROOT"
umask 077
unset DEEPSEEK_API_KEY
export HF_HUB_DISABLE_TELEMETRY=1
if [[ "${1:-}" == "prepare" ]]; then
  shift
  unset HF_HUB_OFFLINE TRANSFORMERS_OFFLINE
  command -v ffmpeg >/dev/null || { echo "Для PCM нужен ffmpeg" >&2; exit 1; }
  exec "$PYTHON" -u scripts/course_stt_switchlingua_adapter.py --phase prepare "$@"
elif [[ "${1:-}" == "train" ]]; then
  shift
  export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
  exec "$PYTHON" -u scripts/course_stt_switchlingua_adapter.py --phase train "$@"
else
  echo "Использование: $0 prepare|train --allow-noncommercial [--accept-script-labels]" >&2
  exit 1
fi
