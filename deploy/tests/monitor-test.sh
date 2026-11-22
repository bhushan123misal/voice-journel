#!/bin/bash
# Tests monitor.sh against a stand-in /healthz: every alert, and the healthy case.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
PORT="${PORT:-8797}"
python3 - "$PORT" <<'PY' &
import http.server, json, sys
good = {"status": "ok", "database": True, "worker_heartbeat_age_s": 3.0,
        "oldest_unfinished_age_s": None, "backup_ok": True, "backup_age_h": 5.0,
        "disk_used_pct": 40}
answers = {
    "ok": (200, good),
    "stale": (200, {**good, "worker_heartbeat_age_s": 900.0, "oldest_unfinished_age_s": 7300.0}),
    "nobackup": (200, {**good, "backup_ok": None, "backup_age_h": None}),
    "badbackup": (200, {**good, "backup_ok": False}),
    "full": (200, {**good, "backup_age_h": 50.0, "disk_used_pct": 95}),
    "dbdown": (503, {"status": "error", "database": False}),
    "garbage": (200, "<html>proxy error</html>"),
}
class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        code, body = answers.get(self.path.split("/")[1], (404, ""))
        self.send_response(code)
        self.end_headers()
        self.wfile.write((body if isinstance(body, str) else json.dumps(body)).encode())
    def log_message(self, *args):
        pass
http.server.HTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
PY
SERVER=$!
trap 'kill $SERVER' EXIT
sleep 1

expect() { # expect <case> <exit code> <text the output must contain>
  local out code=0
  out="$(BASE_URL="http://127.0.0.1:$PORT/$1" "$HERE/../monitor.sh")" || code=$?
  if [ "$code" != "$2" ] || ! grep -qF -- "$3" <<< "$out"; then
    echo "FAIL: $1: exit $code, output: $out"; exit 1
  fi
  echo "ok: $1 -> $3"
}
expect ok 0 "ok: no problems"
expect stale 1 "heartbeat is 900 s old"
expect stale 1 "waited 121 minutes"
expect nobackup 1 "No backup has run yet."
expect badbackup 1 "The last backup failed."
expect full 1 "50 hours old"
expect full 1 "95% full"
expect dbdown 1 "cannot open its database"
expect garbage 1 "could not be read"
expect nowhere 1 "did not answer"
printf '\nAll monitor checks passed.\n'
