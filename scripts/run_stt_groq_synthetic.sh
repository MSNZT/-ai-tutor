#!/usr/bin/env bash
# Локальная озвучка, затем явный облачный тест только синтетических реплик.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VOX="${AI_TUTOR_VOX_PYTHON:-$HOME/ai-tutor-validation/tts-benchmark/.venv-mlx/bin/python}"
GROQ="${AI_TUTOR_GROQ_PYTHON:-}"
if [[ -z "$GROQ" ]]; then
  for candidate in "$(command -v python || true)" "$(command -v python3 || true)" "$ROOT/.venv/bin/python"; do
    if [[ -x "$candidate" ]] && "$candidate" -c 'from groq import Groq' >/dev/null 2>&1; then
      GROQ="$candidate"; break
    fi
  done
fi
if [[ ! -x "$VOX" ]]; then
  echo "Не найдено окружение VoxCPM2. Укажи AI_TUTOR_VOX_PYTHON." >&2; exit 1
fi
if [[ -z "$GROQ" || ! -x "$GROQ" ]]; then
  echo "Укажи AI_TUTOR_GROQ_PYTHON — Python, в котором уже запускал свой тест Groq." >&2; exit 1
fi
cd "$ROOT"
umask 077
(
  unset GROQ_API_KEY DEEPSEEK_API_KEY HF_TOKEN HUGGING_FACE_HUB_TOKEN
  export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 HF_HUB_DISABLE_IMPLICIT_TOKEN=1
  "$VOX" -u scripts/course_stt_groq_synthetic.py "$@" --phase prepare
)
exec "$GROQ" -u scripts/course_stt_groq_synthetic.py "$@" --phase compare
