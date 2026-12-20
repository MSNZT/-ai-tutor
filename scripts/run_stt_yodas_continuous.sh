#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# Основное окружение содержит onnxruntime, numpy и huggingface_hub.
PYTHON="${AI_TUTOR_YODAS_PYTHON:-}"
if [[ -z "$PYTHON" ]]; then
  for candidate in "$ROOT/.venv/bin/python" "$ROOT/../ai-tutor-voice/.venv/bin/python" "$ROOT/.venv-qwen/bin/python" "$HOME/ai-tutor-validation/stt-bench/envs/mlx-audio/bin/python"; do
    if [[ -x "$candidate" ]]; then PYTHON="$candidate"; break; fi
  done
fi
if [[ -z "$PYTHON" || ! -x "$PYTHON" ]]; then
  echo "Не найдено локальное окружение Python. Укажи AI_TUTOR_YODAS_PYTHON." >&2; exit 1
fi
cd "$ROOT"
umask 077
export HF_HUB_DISABLE_TELEMETRY=1
if [[ "${1:-}" == "scan" || "${1:-}" == "prepare" ]]; then unset HF_HUB_OFFLINE; fi
if [[ "${1:-}" == "prepare" ]]; then
  command -v ffmpeg >/dev/null || { echo "Не найден ffmpeg" >&2; exit 1; }
fi
exec "$PYTHON" -u scripts/course_stt_yodas_continuous.py "$@"
