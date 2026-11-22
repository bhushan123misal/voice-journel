#!/bin/bash
# Check a running stack: the end-to-end test through Caddy over HTTPS, that the worker
# has no network and the API cannot reach the internet, and that the MCP server asks
# for a sign-in, reads the database read-only and sees no audio.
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

printf '\n== MCP server\n'
MCP_URL="https://mcp.$DOMAIN"
status() { curl -s -o /dev/null -w '%{http_code}' "$@"; }
[ "$(status -X POST "$MCP_URL/mcp" -H 'Content-Type: application/json' \
      -H 'Accept: application/json, text/event-stream' -d '{}')" = 401 ] ||
  { echo "FAIL: /mcp without a token is not 401"; exit 1; }
echo "ok: /mcp without a token -> 401"
[ "$(status "$MCP_URL/.well-known/oauth-protected-resource/mcp")" = 200 ] ||
  { echo "FAIL: no sign-in metadata"; exit 1; }
echo "ok: sign-in metadata -> 200"
docker compose exec -T mcp python - <<'EOF'
import sqlite3, sys
from pathlib import Path
from diary.core.db import connect_readonly
try:
    Path("/data/db/probe").write_text("x")
    sys.exit("FAIL: the MCP server can write to /data/db")
except OSError:
    print("ok: /data/db is read-only")
if Path("/data/audio").exists():
    sys.exit("FAIL: the MCP server can see /data/audio")
print("ok: no audio folder")
conn = connect_readonly(Path("/data/db/notes.db"))
try:
    conn.execute("DELETE FROM notes")
    sys.exit("FAIL: the MCP connection can write")
except sqlite3.OperationalError:
    pass
count = conn.execute("SELECT COUNT(*) FROM notes").fetchone()[0]
print(f"ok: the database reads ({count} notes)")
EOF
if docker compose exec -T mcp python -c \
    "import socket; socket.create_connection(('api', 8000), timeout=3)" 2>/dev/null; then
  echo "FAIL: the MCP server can reach the API"; exit 1
fi
echo "ok: the MCP server cannot reach the API"

printf '\nAll container checks passed.\n'
