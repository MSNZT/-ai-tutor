#!/usr/bin/env bash
# Full autonomous A0 acceptance; no microphone, UI clicks or human answers.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CONFIG_ROOT="${1:-$ROOT}"
if [[ $# -gt 0 ]]; then shift; fi
CONFIG_ROOT="$(cd "$CONFIG_ROOT" && pwd)"
VOICE="${AI_TUTOR_VOICE_ROOT:-$CONFIG_ROOT}"
if [[ ! -x "$VOICE/.venv/bin/python" ]]; then VOICE="$CONFIG_ROOT"; fi
if [[ ! -x "$VOICE/.venv/bin/python" || ! -f "$VOICE/src/ai_tutor/inference/supertonic_tts.py" ]]; then
  echo "Выполни bash scripts/setup.sh или явно укажи AI_TUTOR_VOICE_ROOT." >&2
  exit 1
fi
ARCHIVE="$ROOT/reports/a0-voice-acceptance-$(date +%Y%m%d-%H%M%S).zip"
exec "$VOICE/.venv/bin/python" "$ROOT/scripts/voice_beta_tester.py" \
  --voice-root "$VOICE" --config-root "$CONFIG_ROOT" \
  --mode pcm --scenario acceptance --tts-backend "${AI_TUTOR_TTS_BACKEND:-supertonic}" \
  --sessions 100 --max-turns 1800 --max-minutes 240 --max-requests 1500 --budget 2.00 \
  --pause-every 17 --asr-policy asr --require-full-route --allow-live \
  --archive "$ARCHIVE" "$@"
