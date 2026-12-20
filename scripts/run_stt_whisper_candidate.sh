#!/usr/bin/env bash
# Один уже скачанный Whisper, прежние реальные записи, никакого API.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PYTHON="${AI_TUTOR_WHISPER_PYTHON:-$ROOT/.venv-whisper/bin/python}"
if [[ ! -x "$PYTHON" ]]; then
  echo "Укажи AI_TUTOR_WHISPER_PYTHON — прежнее окружение Whisper." >&2; exit 1
fi
cd "$ROOT"
umask 077
unset GROQ_API_KEY DEEPSEEK_API_KEY HF_TOKEN HUGGING_FACE_HUB_TOKEN
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 HF_HUB_DISABLE_IMPLICIT_TOKEN=1
exec "$PYTHON" -u scripts/course_stt_whisper_candidate.py "$@"
