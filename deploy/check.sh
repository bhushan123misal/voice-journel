#!/bin/bash
# Check a running stack: the end-to-end test through Caddy over HTTPS, then that the
# worker has no network and the API cannot reach the internet.
#
#   cd deploy && docker compose up -d --build --wait && ./check.sh
#
# Works on the laptop (DOMAIN=localhost) and on the server. The end-to-end test
# creates one note and deletes it again.
set -euo pipefail
cd "$(dirname "$0")"

setting() { sed -n "s/^$1=//p" "$2" | tail -n 1; }
DOMAIN="$(setting DOMAIN caddy.env)"
APP_TOKEN="$(setting APP_TOKEN api.env)"
export BASE_URL="https://api.$DOMAIN/v1" APP_TOKEN

if [ "$DOMAIN" = localhost ]; then
  # On the laptop, Caddy signs api.localhost with its own local authority.
  CA="$(mktemp)"
  trap 'rm -f "$CA"' EXIT
  docker compose exec -T caddy cat /data/caddy/pki/authorities/local/root.crt > "$CA"
  export CURL_CA_BUNDLE="$CA"
fi

../server/scripts/e2e.sh

# Tries a few ways out. Prints what it reached and exits 1 if any of them worked.
PROBE='
import socket, sys
reached = []
for host, port in [("1.1.1.1", 443), ("8.8.8.8", 53), ("140.82.112.3", 443)]:
    try:
        socket.create_connection((host, port), timeout=3).close()
        reached.append(f"{host}:{port}")
    except OSError:
        pass
try:
    socket.getaddrinfo("github.com", 443)
    reached.append("DNS for github.com")
except OSError:
    pass
print("interfaces:", ", ".join(name for _, name in socket.if_nameindex()))
if reached:
    sys.exit("reached " + ", ".join(reached))
'

printf '\n== network\n'
docker compose exec -T worker python -c "$PROBE"
echo "ok: the worker reaches nothing"
docker compose exec -T api python -c "$PROBE"
echo "ok: the API reaches nothing outside its network"

printf '\nAll container checks passed.\n'
