#!/usr/bin/env bash
# Исследовательский адаптер, не подключается к runtime.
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
unset DEEPSEEK_API_KEY HF_TOKEN HUGGING_FACE_HUB_TOKEN HF_HUB_OFFLINE TRANSFORMERS_OFFLINE
export HF_HUB_DISABLE_TELEMETRY=1 HF_HUB_DISABLE_IMPLICIT_TOKEN=1
command -v ffmpeg >/dev/null || { echo "Для PCM нужен ffmpeg" >&2; exit 1; }
"$PYTHON" -u scripts/course_stt_codeswitch_training.py "$@" --phase prepare
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
exec "$PYTHON" -u scripts/course_stt_codeswitch_training.py "$@" --phase train
