#!/usr/bin/env bash
# No network, microphone, LLM or learner DB.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
VOICE="${AI_TUTOR_VOICE_ROOT:-$ROOT}/.venv/bin/python"
CORPUS="${AI_TUTOR_STT_SMOKE_CORPUS:-$HOME/ai-tutor-validation/stt-bench/20261216-224654-9c8388/corpus/audio}"
[[ -x "$VOICE" ]] || { echo "Existing voice Python not found: $VOICE" >&2; exit 1; }
"$VOICE" -B scripts/tests/test_course_qwen_runtime.py
"$VOICE" -B scripts/tests/test_course_voice_repairs.py
"$VOICE" -B course/tests/test_ui_pronunciation.py
[[ -d "$CORPUS" ]] || { echo "Set AI_TUTOR_STT_SMOKE_CORPUS to existing WAV directory" >&2; exit 2; }
"$VOICE" -B - "$CORPUS" <<'PY'
import sys,wave
from pathlib import Path
sys.path.insert(0,str(Path.cwd()/"scripts"))
from course_qwen_runtime import smoke
paths=[]
for p in sorted(Path(sys.argv[1]).rglob("*.wav")):
    try:
        with wave.open(str(p),"rb") as w:
            if (w.getnchannels(),w.getsampwidth(),w.getframerate())==(1,2,16000) and 1600<=w.getnframes()<=160000:
                paths.append(p)
    except (OSError,wave.Error,EOFError):
        continue
    if len(paths)==6:break
if not paths:raise SystemExit("No usable existing WAV samples")
raise SystemExit(smoke(paths))
PY
