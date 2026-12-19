#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
VOICE="${AI_TUTOR_VOICE_ROOT:-$ROOT}"
VOICE="$(cd "$VOICE" && pwd)"
if [[ ! -x "$VOICE/.venv/bin/python" ]]; then
  echo "Сначала выполни bash scripts/setup.sh" >&2
  exit 1
fi
export AI_TUTOR_STT_BACKEND="${AI_TUTOR_STT_BACKEND:-qwen}"
export AI_TUTOR_TTS_BACKEND="${AI_TUTOR_TTS_BACKEND:-supertonic}"
if [[ "$AI_TUTOR_STT_BACKEND" == qwen ]]; then
  if [[ -z "${AI_TUTOR_QWEN_PYTHON:-}" ]]; then
    if [[ -x "$ROOT/.venv-qwen/bin/python" ]]; then
      export AI_TUTOR_QWEN_PYTHON="$ROOT/.venv-qwen/bin/python"
    else
      export AI_TUTOR_QWEN_PYTHON="$HOME/ai-tutor-validation/stt-bench/envs/mlx-audio/bin/python"
    fi
  fi
  if [[ ! -x "$AI_TUTOR_QWEN_PYTHON" ]]; then
    echo "Нет окружения Qwen: bash scripts/setup.sh или укажи AI_TUTOR_QWEN_PYTHON." >&2
    exit 1
  fi
fi
if [[ ! -d "$ROOT/web-svelte/node_modules" ]]; then
  echo "Сначала выполни bash scripts/setup.sh — зависимости Svelte не установлены." >&2
  exit 1
fi
# Сборка при каждом запуске исключает показ старого интерфейса после git pull.
(cd "$ROOT/web-svelte" && npm run build)
HOST="${AI_TUTOR_LAN_IP:-$(ipconfig getifaddr en0 || true)}"
if [[ -z "$HOST" ]]; then
  echo "Не удалось определить Wi-Fi IP. Укажи AI_TUTOR_LAN_IP." >&2
  exit 1
fi
if ! command -v mkcert >/dev/null; then
  echo "Для доверенного HTTPS нужен mkcert: brew install mkcert" >&2
  exit 1
fi
umask 077
DIR="$ROOT/data/lan-tls"
mkdir -p "$DIR"
chmod 700 "$DIR"
CERT="$DIR/lan-$HOST.pem"
KEY="$DIR/lan-$HOST-key.pem"
CA="$(mkcert -CAROOT)/rootCA.pem"
if [[ ! -f "$CERT" || ! -f "$KEY" || ! -f "$CA" ]] || ! openssl x509 -in "$CERT" -noout -checkend 604800 >/dev/null 2>&1 || ! openssl verify -CAfile "$CA" "$CERT" >/dev/null 2>&1 || [[ "$(openssl x509 -in "$CERT" -pubkey -noout)" != "$(openssl pkey -in "$KEY" -pubout)" ]]; then
  echo "Создаю сертификат для текущего IP и CA…"
  mkcert -cert-file "$CERT" -key-file "$KEY" "$HOST" localhost 127.0.0.1
fi
openssl verify -CAfile "$CA" "$CERT" >/dev/null
openssl x509 -in "$CA" -outform DER -out "$DIR/tutor-ca.cer"
echo "Если телефон ещё не доверяет этому CA, установи только публичный сертификат:"
echo "$DIR/tutor-ca.cer"
openssl x509 -in "$CA" -noout -subject -fingerprint -sha256
echo "Android: установи файл именно как сертификат CA (не Wi-Fi или VPN), затем открой Chrome."
echo "Mac: если браузер не доверяет сертификату, выполни mkcert -install один раз."
echo "На iOS включи полное доверие в Настройки → Основные → Об этом устройстве → Доверие сертификатам."
echo "Никогда не передавай rootCA-key.pem или lan-*-key.pem."
echo "Подключи телефон к тому же Wi-Fi. Не открывай порт в интернет."
exec "$VOICE/.venv/bin/python" scripts/course_lan.py --voice-root "$VOICE" --host "$HOST" --port 8443 --cert "$CERT" --key "$KEY"
