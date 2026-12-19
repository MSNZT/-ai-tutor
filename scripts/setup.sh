#!/usr/bin/env bash
# Установка в одном checkout, без загрузки весов моделей и изменения БД.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
if [[ "$(uname -s)" != Darwin || "$(uname -m)" != arm64 ]]; then
  echo "Голосовой продукт рассчитан на macOS Apple Silicon." >&2; exit 1
fi
for tool in uv node npm mkcert; do
  command -v "$tool" >/dev/null || { echo "Не установлен $tool. Установи: brew install uv node mkcert" >&2; exit 1; }
done
# pyproject.toml и uv.lock из проверенного голосового runtime.
uv sync --locked --inexact
uv pip install --python "$ROOT/.venv/bin/python" 'fsrs==6.3.0'
QWEN="${AI_TUTOR_QWEN_PYTHON:-}"
if [[ -z "$QWEN" ]]; then
  for candidate in "$ROOT/.venv-qwen/bin/python" "$HOME/ai-tutor-validation/stt-bench/envs/mlx-audio/bin/python"; do
    if [[ -x "$candidate" ]]; then QWEN="$candidate"; break; fi
  done
fi
if [[ -z "$QWEN" ]]; then
  uv venv --python 3.12 "$ROOT/.venv-qwen"
  QWEN="$ROOT/.venv-qwen/bin/python"
  uv pip install --python "$QWEN" 'mlx==0.32.5' 'mlx-audio==0.6.12'
fi
if [[ ! -x "$QWEN" ]]; then echo "Некорректный AI_TUTOR_QWEN_PYTHON" >&2; exit 1; fi
"$QWEN" - <<'PY'
import importlib.metadata as m
expected={"mlx":"0.32.5","mlx-audio":"0.6.12"}
for name,version in expected.items():
    try: actual=m.version(name)
    except m.PackageNotFoundError: actual="не установлен"
    if actual!=version:
        raise SystemExit(f"Окружение Qwen: {name} {actual}; требуется {version}. Укажи отдельный AI_TUTOR_QWEN_PYTHON.")
PY
# Никаких весов из Hub не скачиваем автоматически.
(cd "$ROOT/web-svelte" && if [[ -f package-lock.json ]]; then npm ci; else npm install; fi && npm run build)
echo "Готово. Запуск: bash scripts/course_lan.sh"
echo "Если Qwen ещё не скачан, см. README.md → Модели."
