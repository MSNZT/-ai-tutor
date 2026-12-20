#!/usr/bin/env bash
# Два последовательных процесса: синтез -> распознавание. Никаких загрузок или LLM.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VOX="${AI_TUTOR_VOX_PYTHON:-$HOME/ai-tutor-validation/tts-benchmark/.venv-mlx/bin/python}"
QWEN="${AI_TUTOR_QWEN_PYTHON:-}"
if [[ -z "$QWEN" ]]; then
  for candidate in "$ROOT/.venv-qwen/bin/python" "$HOME/ai-tutor-validation/stt-bench/envs/mlx-audio/bin/python"; do
    if [[ -x "$candidate" ]]; then QWEN="$candidate"; break; fi
  done
fi
if [[ ! -x "$VOX" || ! -x "$QWEN" ]]; then
  echo "Не найдено прежнее окружение VoxCPM2 или Qwen. Укажи AI_TUTOR_VOX_PYTHON и/или AI_TUTOR_QWEN_PYTHON." >&2
  exit 1
fi
umask 077
unset DEEPSEEK_API_KEY HF_TOKEN HUGGING_FACE_HUB_TOKEN
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 HF_HUB_DISABLE_IMPLICIT_TOKEN=1
"$VOX" -u "$ROOT/scripts/course_stt_codeswitch.py" --phase prepare "$@"
exec "$QWEN" -u "$ROOT/scripts/course_stt_codeswitch.py" --phase evaluate "$@"
