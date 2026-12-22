#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT/web-svelte"
# Проверка использует установленные зависимости; установка — отдельный этап setup.
if [[ ! -x node_modules/.bin/svelte-check || ! -x node_modules/.bin/vite ]]; then
  echo "Сначала установи зависимости web-svelte: npm install (один раз)." >&2
  exit 1
fi
npm run check
npm test
npm run build
node scripts/bundle-report.mjs
