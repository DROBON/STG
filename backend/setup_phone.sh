#!/bin/sh
# Generate local-only TLS identity and token in Termux private storage.
set -eu
umask 077
config="${STG_PHONE_DIR:-$HOME/.stg-phone}"
mkdir -p "$config"
chmod 700 "$config"
if [ ! -f "$config/cert.pem" ] && [ ! -f "$config/key.pem" ]; then
  openssl req -x509 -newkey rsa:2048 -sha256 -nodes -days 90 \
    -keyout "$config/key.pem" -out "$config/cert.pem" \
    -subj '/CN=localhost' -addext 'subjectAltName=IP:127.0.0.1,DNS:localhost' >/dev/null 2>&1
elif [ ! -f "$config/cert.pem" ] || [ ! -f "$config/key.pem" ]; then
  echo 'Certificate or key is missing. Repair the private configuration before continuing.' >&2
  exit 1
fi
if [ ! -f "$config/token" ]; then
  python3 -c 'import secrets; print(secrets.token_hex(32))' > "$config/token"
fi
chmod 600 "$config/cert.pem" "$config/key.pem" "$config/token"
printf 'Backend URL: https://127.0.0.1:8765\n'
printf 'Certificate SHA-256 (paste into the app): '
openssl x509 -in "$config/cert.pem" -outform DER | openssl dgst -sha256 | awk '{print $NF}'
printf 'Token stored privately at %s/token (do not share it).\n' "$config"
printf 'Run: python backend/local_bridge.py --config-dir "%s"\n' "$config"
