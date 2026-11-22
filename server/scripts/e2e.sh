#!/bin/bash
# End-to-end check against a running API and worker.
#
#   BASE_URL=http://127.0.0.1:8000/v1 APP_TOKEN=... scripts/e2e.sh [clip.m4a]
#
# Uploads a clip, checks the 201 / 200 / 409 answers, waits for the transcript,
# edits it, and deletes the note again. Exits non-zero on the first failure.
set -euo pipefail

BASE_URL="${BASE_URL:-http://127.0.0.1:8000/v1}"
: "${APP_TOKEN:?set APP_TOKEN}"
HERE="$(cd "$(dirname "$0")" && pwd)"
CLIP="${1:-$HERE/../tests/fixtures/bench.m4a}"
OTHER="$HERE/../tests/fixtures/gym.m4a"
ID="$(uuidgen | tr 'A-Z' 'a-z')"
AUTH="Authorization: Bearer $APP_TOKEN"

# A failed or interrupted run must not leave its test note in the diary, where
# Claude would read it as a real entry.
DELETED=""
cleanup() {
  [ -n "$DELETED" ] && return
  curl -s -o /dev/null -X DELETE "$BASE_URL/notes/$ID" -H "$AUTH" || true
  echo "(removed the test note $ID)"
}
trap cleanup EXIT
trap 'exit 1' INT TERM

say_step() { printf '\n== %s\n' "$1"; }
expect() { # expect <wanted status> <got status> <what>
  if [ "$1" != "$2" ]; then echo "FAIL: $3: wanted $1, got $2"; exit 1; fi
  echo "ok: $3 -> $2"
}
upload() { # upload <file> -> prints the status code
  curl -s -o /dev/null -w '%{http_code}' -X POST "$BASE_URL/notes" -H "$AUTH" \
    --form-string "id=$ID" --form-string "recorded_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
    --form-string "timezone=Asia/Kolkata" --form-string "duration_ms=2700" \
    -F "audio=@$1;type=audio/mp4"
}
field() { # field <name> -> value of that field in the note
  curl -s "$BASE_URL/notes/$ID" -H "$AUTH" |
    python3 -c "import json,sys; print(json.load(sys.stdin).get('$1'))"
}

say_step "health"
expect 200 "$(curl -s -o /dev/null -w '%{http_code}' "$BASE_URL/healthz")" "healthz without a token"
expect 401 "$(curl -s -o /dev/null -w '%{http_code}' "$BASE_URL/notes")" "notes without a token"

say_step "upload $ID"
expect 201 "$(upload "$CLIP")" "first upload"
expect 200 "$(upload "$CLIP")" "same bytes again"
expect 409 "$(upload "$OTHER")" "same id, different bytes"

say_step "wait for the transcript"
for _ in $(seq 1 120); do
  STATUS="$(field status)"
  [ "$STATUS" = "done" ] && break
  [ "$STATUS" = "failed" ] && { echo "FAIL: note failed: $(field last_error)"; exit 1; }
  sleep 1
done
expect done "$STATUS" "status"
echo "transcript: $(field text)"

say_step "edit"
expect 200 "$(curl -s -o /dev/null -w '%{http_code}' -X PATCH "$BASE_URL/notes/$ID" -H "$AUTH" \
  -H 'Content-Type: application/json' -d '{"text":"Edited by the end-to-end check."}')" "edit"
echo "text now: $(field text)"

say_step "audio"
expect 206 "$(curl -s -o /dev/null -w '%{http_code}' "$BASE_URL/notes/$ID/audio" -H "$AUTH" \
  -H 'Range: bytes=0-99')" "audio with a range"

say_step "delete"
expect 204 "$(curl -s -o /dev/null -w '%{http_code}' -X DELETE "$BASE_URL/notes/$ID" -H "$AUTH")" "delete"
DELETED=1
expect 404 "$(curl -s -o /dev/null -w '%{http_code}' "$BASE_URL/notes/$ID" -H "$AUTH")" "get after delete"

printf '\nAll end-to-end checks passed.\n'
