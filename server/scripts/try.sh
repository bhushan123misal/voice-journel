#!/bin/bash
# Upload one recording to the server started by scripts/dev.sh, wait for the
# transcript, and print it. Then list today's notes.
#
#   scripts/try.sh path/to/a-recording.m4a
set -euo pipefail
cd "$(dirname "$0")/.."

FILE="${1:?usage: scripts/try.sh <recording.m4a>}"
[ -f "$FILE" ] || { echo "No such file: $FILE"; exit 1; }
BASE_URL="${BASE_URL:-http://127.0.0.1:8000/v1}"
APP_TOKEN="${APP_TOKEN:-$(cat "${DIARY_DATA_DIR:-.localdata}/dev-token" 2>/dev/null || true)}"
[ -n "$APP_TOKEN" ] || { echo "Start the server first with scripts/dev.sh"; exit 1; }
AUTH="Authorization: Bearer $APP_TOKEN"

ID="$(uuidgen | tr 'A-Z' 'a-z')"
# The note's day comes from this time zone (CLAUDE.md rule 5). On the Mac it is read
# from /etc/localtime; elsewhere, set TIMEZONE, for example TIMEZONE=Asia/Kolkata.
TIMEZONE="${TIMEZONE:-$(readlink /etc/localtime 2>/dev/null | sed 's#.*/zoneinfo/##' || true)}"
[ -n "$TIMEZONE" ] || { echo "Set TIMEZONE to your time zone, for example TIMEZONE=Asia/Kolkata"; exit 1; }
DURATION_MS="$(uv run python -c 'import av, sys
try:
    with av.open(sys.argv[1]) as c:
        length = c.duration  # microseconds, or None if the file does not say
except (av.error.FFmpegError, OSError):
    length = None
if length is None:
    sys.exit(f"Could not read the length of {sys.argv[1]}. Is it an audio recording?")
print(max(500, length // 1000))' "$FILE")"

echo "Uploading $(basename "$FILE") ($((DURATION_MS / 1000)) s)..."
STATUS="$(curl -s -o /dev/null -w '%{http_code}' -X POST "$BASE_URL/notes" -H "$AUTH" \
  --form-string "id=$ID" --form-string "recorded_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
  --form-string "timezone=$TIMEZONE" --form-string "duration_ms=$DURATION_MS" \
  -F "audio=@$FILE;type=audio/mp4")"
[ "$STATUS" = "201" ] || { echo "Upload failed: HTTP $STATUS"; exit 1; }

note() { curl -s "$BASE_URL/notes/$ID" -H "$AUTH"; }
field() { python3 -c "import json, sys; print(json.load(sys.stdin).get('$1') or '')"; }

printf "Transcribing"
for _ in $(seq 1 600); do
  STATE="$(note | field status)"
  [ "$STATE" = "done" ] || [ "$STATE" = "failed" ] && break
  printf "."
  sleep 1
done
echo

if [ "$STATE" = "done" ]; then
  echo "Transcript: $(note | field text)"
else
  echo "Not transcribed ($STATE): $(note | field last_error)"
fi

echo
echo "Today's notes:"
TODAY="$(TZ="$TIMEZONE" date +%Y-%m-%d)"  # the day where the note was recorded (rule 5)
curl -s "$BASE_URL/notes?start_date=$TODAY&end_date=$TODAY" -H "$AUTH" | python3 -c '
import json, sys
from datetime import datetime
from zoneinfo import ZoneInfo
for n in reversed(json.load(sys.stdin)["notes"]):
    when = datetime.fromisoformat(n["recorded_at"].replace("Z", "+00:00"))
    local = when.astimezone(ZoneInfo(n["timezone"])).strftime("%H:%M")
    print(f"  {local}  [{n['"'"'status'"'"']}]  {n['"'"'text'"'"'] or ""}")'
