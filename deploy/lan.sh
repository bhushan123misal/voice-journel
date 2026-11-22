#!/bin/bash
# Laptop trial: lets the iPhone, on the same Wi-Fi, use the server running in Docker on
# this Mac. Nothing is reachable from outside the local network.
#
#   deploy/lan.sh          start (or restart) Caddy with the LAN address
#   deploy/lan.sh off      back to the normal Caddy setup
set -euo pipefail
cd "$(dirname "$0")"

if [ "${1:-}" = off ]; then
  docker compose up -d --force-recreate --wait caddy
  echo "Caddy is back to its normal setup."
  exit 0
fi

LAN_IP="${LAN_IP:-$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || true)}"
[ -n "$LAN_IP" ] || { echo "No Wi-Fi address found. Set LAN_IP=<the Mac's address>."; exit 1; }
export LAN_IP

docker compose up -d --wait api worker mcp
docker compose -f compose.yaml -f compose.lan.yaml up -d --force-recreate --wait caddy
mkdir -p lan
# Caddy makes its local authority shortly after it starts. Wait for it.
for _ in $(seq 1 30); do
  if docker compose exec -T caddy test -s /data/caddy/pki/authorities/local/root.crt; then
    docker compose exec -T caddy cat /data/caddy/pki/authorities/local/root.crt > lan/caddy-root.crt
    break
  fi
  sleep 1
done
[ -s lan/caddy-root.crt ] || { echo "Caddy has not made its certificate. Check: docker compose logs caddy"; exit 1; }
for _ in $(seq 1 20); do
  curl -s -o /dev/null --cacert lan/caddy-root.crt "https://$LAN_IP/v1/healthz" && break
  sleep 1
done
curl -sf -o /dev/null --cacert lan/caddy-root.crt "https://$LAN_IP/v1/healthz" ||
  { echo "Caddy does not answer at https://$LAN_IP yet. Check: docker compose logs caddy"; exit 1; }

cat <<MSG

  The API answers at https://$LAN_IP/v1 on this Wi-Fi.

  On the iPhone, once:
    1. AirDrop deploy/lan/caddy-root.crt to the phone (Finder: right-click, Share,
       AirDrop), then open Settings: "Profile Downloaded", Install.
    2. Settings, General, About, Certificate Trust Settings: turn on full trust for
       "Caddy Local Authority".

  In the app's Settings:
    Address:  https://$LAN_IP
    Token:    $(sed -n 's/^APP_TOKEN=//p' api.env)

  Then start the app with: app/scripts/expo-go.sh
  When you are done: deploy/lan.sh off
MSG
