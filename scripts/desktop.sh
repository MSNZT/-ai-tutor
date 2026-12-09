#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
if [[ ! -x .venv/bin/python ]]; then
  echo 'Не найдено окружение .venv. Сначала установи зависимости проекта.' >&2
  exit 1
fi
export AI_TUTOR_HOME="$ROOT"
export AI_TUTOR_GUIDED="${AI_TUTOR_GUIDED:-1}"
# Tested English architecture is the normal desktop path; explicit overrides remain possible.
export AI_TUTOR_ORCHESTRATOR="${AI_TUTOR_ORCHESTRATOR:-1}"
export AI_TUTOR_PEDAGOGY="${AI_TUTOR_PEDAGOGY:-1}"
export AI_TUTOR_PROMPT_PROFILE="${AI_TUTOR_PROMPT_PROFILE:-compact-v2}"
export AI_TUTOR_PROVIDER="${AI_TUTOR_PROVIDER:-local}"
if [[ "$AI_TUTOR_PROVIDER" == "deepseek" && -z "${DEEPSEEK_API_KEY:-}" ]]; then
  if [[ ! -t 0 ]]; then
    echo 'Установи DEEPSEEK_API_KEY для облачного режима.' >&2
    exit 1
  fi
  read -r -s -p 'DeepSeek API key: ' DEEPSEEK_API_KEY
  printf '\n' >&2
  if [[ -z "$DEEPSEEK_API_KEY" ]]; then
    echo 'Ключ не введён.' >&2
    exit 1
  fi
  export DEEPSEEK_API_KEY
fi
export AI_TUTOR_MODEL="${AI_TUTOR_MODEL:-gemma-12b-q4}"
exec swift run --package-path "$ROOT/desktop" AITutorDesktop "$ROOT"
