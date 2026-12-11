#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
VOICE="${AI_TUTOR_VOICE_ROOT:-$ROOT/../ai-tutor-voice}"
if [[ ! -d "$VOICE" ]]; then
  git fetch origin voice-first/phase-1
  git worktree add --detach "$VOICE" FETCH_HEAD
fi
VOICE="$(cd "$VOICE" && pwd)"
if [[ ! -f "$VOICE/src/ai_tutor/inference/supertonic_tts.py" ]]; then
  echo "Укажи рабочую голосовую ветку через AI_TUTOR_VOICE_ROOT." >&2
  exit 1
fi
if [[ ! -x "$VOICE/.venv/bin/python" ]]; then
  (cd "$VOICE" && uv sync --locked)
fi
mkdir -p "$VOICE/resources/models" "$VOICE/data/models"
if [[ ! -f "$VOICE/resources/models/silero_vad.onnx" && -f "$ROOT/resources/models/silero_vad.onnx" ]]; then
  cp -n "$ROOT/resources/models/silero_vad.onnx" "$VOICE/resources/models/"
fi
if [[ ! -f "$VOICE/data/models/hubert_phoneme_int8.onnx" && -f "$ROOT/data/models/hubert_phoneme_int8.onnx" ]]; then
  cp -n "$ROOT/data/models/hubert_phoneme_int8.onnx" "$VOICE/data/models/"
fi
if [[ ! -f "$VOICE/resources/models/silero_vad.onnx" ]]; then
  echo "Не найден silero_vad.onnx в $VOICE/resources/models. Используй файл из установленного голосового репетитора." >&2
  exit 1
fi
if [[ -z "${DEEPSEEK_API_KEY:-}" && -t 0 ]]; then
  read -r -s -p 'DeepSeek API key (Enter — только Gemma): ' DEEPSEEK_API_KEY
  printf '\n' >&2
  export DEEPSEEK_API_KEY
fi
# Build a real app bundle so macOS can request microphone access.
swift build --package-path "$ROOT/desktop" --product AITutorCourseBeta -c release
BIN="$(swift build --package-path "$ROOT/desktop" -c release --show-bin-path)"
APP="$ROOT/desktop/.build/AITutorCourseBeta.app"
mkdir -p "$APP/Contents/MacOS"
cp "$BIN/AITutorCourseBeta" "$APP/Contents/MacOS/"
cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleExecutable</key><string>AITutorCourseBeta</string>
<key>CFBundleIdentifier</key><string>local.aitutor.coursebeta</string>
<key>CFBundleName</key><string>AI Tutor Beta</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleVersion</key><string>1</string>
<key>NSMicrophoneUsageDescription</key><string>Запись твоего голоса для практики английского языка.</string>
</dict></plist>
PLIST
codesign --force --sign - "$APP"
exec "$APP/Contents/MacOS/AITutorCourseBeta" "$ROOT" "$VOICE"
