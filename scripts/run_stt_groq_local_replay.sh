#!/usr/bin/env bash
# Только повторное распознавание ранее сохранённых WAV, без API и TTS.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WHISPER="${AI_TUTOR_WHISPER_PYTHON:-$ROOT/.venv-whisper/bin/python}"
QWEN="${AI_TUTOR_QWEN_PYTHON:-}"
if [[ -z "$QWEN" ]]; then
  for candidate in "$ROOT/.venv-qwen/bin/python" "$HOME/ai-tutor-validation/stt-bench/envs/mlx-audio/bin/python"; do
    if [[ -x "$candidate" ]]; then QWEN="$candidate"; break; fi
  done
fi
if [[ ! -x "$WHISPER" || ! -x "$QWEN" ]]; then
  echo "Укажи прежние окружения через AI_TUTOR_WHISPER_PYTHON и AI_TUTOR_QWEN_PYTHON." >&2; exit 1
fi
cd "$ROOT"
umask 077
unset GROQ_API_KEY DEEPSEEK_API_KEY HF_TOKEN HUGGING_FACE_HUB_TOKEN
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 HF_HUB_DISABLE_IMPLICIT_TOKEN=1
"$WHISPER" -u scripts/course_stt_groq_local_replay.py "$@" --phase whisper
exec "$QWEN" -u scripts/course_stt_groq_local_replay.py "$@" --phase qwen
