#!/bin/bash
# The checks behind the monitoring alerts (implementation plan, step 5.2). It prints
# one line per problem and exits 1 if there is any. It needs only the public /healthz,
# so it runs from outside the server: .github/workflows/monitor.yml runs it on a
# schedule, and GitHub emails me when it fails (SPEC 10.1).
#
#   BASE_URL=https://api.<domain>/v1 deploy/monitor.sh
#
# It reports: no answer, a database that does not open, a stale worker heartbeat, a
# note waiting too long, a failed or old backup, and a nearly full disk.
set -uo pipefail
BASE_URL="${BASE_URL:?set BASE_URL, for example https://api.example.com/v1}"
HEARTBEAT_MAX_S="${HEARTBEAT_MAX_S:-120}"
WAIT_MAX_MIN="${WAIT_MAX_MIN:-60}"
BACKUP_MAX_H="${BACKUP_MAX_H:-26}"
DISK_MAX_PCT="${DISK_MAX_PCT:-90}"
problems=()

health="$(curl -s --max-time 20 -w '\n%{http_code}' "$BASE_URL/healthz")"
code="${health##*$'\n'}"
body="${health%$'\n'*}"
# 200 is healthy; 503 means the server answered but cannot open its database.
if [ "$code" != 200 ] && [ "$code" != 503 ]; then
  problems+=("The server did not answer /healthz (HTTP ${code:-none}).")
else
  # The answer is read as data, never run as code. The limits come in as arguments.
  while IFS= read -r line; do
    [ -n "$line" ] && problems+=("$line")
  done < <(printf '%s' "$body" | python3 -c '
import json, sys
max_heartbeat, max_wait_min, max_backup_h, max_disk = map(float, sys.argv[1:5])
number = (int, float)
try:
    health = json.loads(sys.stdin.read())
    assert isinstance(health, dict)
except (ValueError, AssertionError):
    print("The /healthz answer could not be read.")
    sys.exit()
if health.get("database") is not True:
    print("The server cannot open its database.")
    sys.exit()
heartbeat = health.get("worker_heartbeat_age_s")
if not isinstance(heartbeat, number):
    print("The worker has never written a heartbeat.")
elif heartbeat > max_heartbeat:
    print(f"The worker heartbeat is {int(heartbeat)} s old: the worker is not running.")
waiting = health.get("oldest_unfinished_age_s")
if isinstance(waiting, number) and waiting > max_wait_min * 60:
    print(f"A note has waited {int(waiting // 60)} minutes to be transcribed.")
backup_ok, backup_age = health.get("backup_ok"), health.get("backup_age_h")
if backup_ok is None:
    print("No backup has run yet.")
elif backup_ok is False:
    print("The last backup failed. Its log on the server says why.")
elif isinstance(backup_age, number) and backup_age > max_backup_h:
    print(f"The last good backup is {int(backup_age)} hours old.")
disk = health.get("disk_used_pct")
if isinstance(disk, number) and disk >= max_disk:
    print(f"The disk with the data folder is {int(disk)}% full.")
' "$HEARTBEAT_MAX_S" "$WAIT_MAX_MIN" "$BACKUP_MAX_H" "$DISK_MAX_PCT")
fi

if [ "${#problems[@]}" -eq 0 ]; then
  echo "ok: no problems"
  exit 0
fi
printf '%s\n' "${problems[@]}"
exit 1
