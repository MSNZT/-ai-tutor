#!/usr/bin/env bash
# One local integration gate; no learner DB or paid provider requests.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
VOICE="${AI_TUTOR_VOICE_ROOT:-$ROOT}"
PY="$VOICE/.venv/bin/python"
if [[ ! -x "$PY" ]]; then
  echo "Не найдено окружение проекта: $PY" >&2
  exit 1
fi
OUT="$HOME/ai-tutor-validation/course-vox-integration/$(date +%Y%m%d-%H%M%S)"
mkdir -p "$OUT"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
echo "Reports: $OUT"
"$PY" scripts/tests/test_course_vox_runtime.py 2>&1 | tee "$OUT/protocol-tests.log"
"$PY" scripts/check_course_vox_stack.py --voice-root "$VOICE" --output "$OUT/stack" "$@" 2>&1 | tee "$OUT/stack.log"
printf "\nReports: %s\n" "$OUT"
open "$OUT"
