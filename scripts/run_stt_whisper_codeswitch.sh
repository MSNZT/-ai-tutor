#!/usr/bin/env bash
# Используем прежнюю среду Whisper; один процесс MLX на модель.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PYTHON="${AI_TUTOR_WHISPER_PYTHON:-$HOME/ai-tutor-validation/stt-bench/envs/mlx-audio/bin/python}"
if [[ ! -x "$PYTHON" ]]; then
  echo "Не найдено прежнее окружение Whisper. Укажи AI_TUTOR_WHISPER_PYTHON." >&2
  exit 1
fi
umask 077
unset DEEPSEEK_API_KEY HF_TOKEN HUGGING_FACE_HUB_TOKEN
export HF_HUB_DISABLE_TELEMETRY=1 HF_HUB_DISABLE_IMPLICIT_TOKEN=1
exec "$PYTHON" -u "$ROOT/scripts/course_stt_whisper_codeswitch.py" "$@"
