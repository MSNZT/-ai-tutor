#!/usr/bin/env bash
# Отдельная среда Whisper, один процесс MLX на модель.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PYTHON="${AI_TUTOR_WHISPER_PYTHON:-}"
if [[ -z "$PYTHON" ]]; then
  for candidate in "$ROOT/.venv-whisper/bin/python" "$HOME/ai-tutor-validation/stt-bench/envs/mlx-audio/bin/python"; do
    if [[ -x "$candidate" ]] && "$candidate" -c 'from importlib.metadata import version; version("mlx-whisper")' >/dev/null 2>&1; then
      PYTHON="$candidate"; break
    fi
  done
fi
if [[ ! -x "$PYTHON" ]]; then
  echo "Не найдено окружение с mlx-whisper. См. docs/TESTING.md §17 или укажи AI_TUTOR_WHISPER_PYTHON." >&2
  exit 1
fi
umask 077
unset DEEPSEEK_API_KEY HF_TOKEN HUGGING_FACE_HUB_TOKEN
export HF_HUB_DISABLE_TELEMETRY=1 HF_HUB_DISABLE_IMPLICIT_TOKEN=1
exec "$PYTHON" -u "$ROOT/scripts/course_stt_whisper_codeswitch.py" "$@"
