#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT/web-svelte"
if [[ -f package-lock.json ]]; then npm ci; else npm install; fi
npm run check
npm test
npm run build
node scripts/bundle-report.mjs
npm run test:e2e
