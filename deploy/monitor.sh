#!/bin/bash
# The checks behind the monitoring alerts (implementation plan, step 5.2). It prints
# one line per problem and exits 1 if there is any, so whatever sends the emails can
# run it and mail its output. What sends them is still open (SPEC 10.1).
#
#   BASE_URL=https://api.<domain>/v1 deploy/monitor.sh
#
# From outside the server it checks what /healthz reports: that the server answers,
# the database opens, the worker's heartbeat is fresh and no note has waited too
# long. On the server, with the data folder present, it also checks last night's
# backup and the free disk space.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
BASE_URL="${BASE_URL:?set BASE_URL, for example https://api.example.com/v1}"
DATA_DIR="${DATA_DIR:-$HERE/data}"
HEARTBEAT_MAX_S="${HEARTBEAT_MAX_S:-120}"
WAIT_MAX_MIN="${WAIT_MAX_MIN:-60}"
BACKUP_MAX_H="${BACKUP_MAX_H:-26}"
DISK_MAX_PCT="${DISK_MAX_PCT:-90}"
problems=()

health="$(curl -s --max-time 15 -w '\n%{http_code}' "$BASE_URL/healthz")"
code="${health##*$'\n'}"
body="${health%$'\n'*}"
if [ "$code" != 200 ]; then
  problems+=("The server did not answer /healthz (HTTP ${code:-none}).")
else
  read -r database heartbeat waiting < <(printf '%s' "$body" | python3 -c '
import json, sys
h = json.load(sys.stdin)
print(h.get("database"), h.get("worker_heartbeat_age_s"), h.get("oldest_unfinished_age_s"))')
  [ "$database" = True ] || problems+=("The server cannot open its database.")
  if [ "$heartbeat" = None ]; then
    problems+=("The worker has never written a heartbeat.")
  elif python3 -c "import sys; sys.exit(not $heartbeat > $HEARTBEAT_MAX_S)"; then
    problems+=("The worker's heartbeat is ${heartbeat%.*} s old: the worker is not running.")
  fi
  if [ "$waiting" != None ] && python3 -c "import sys; sys.exit(not $waiting > $WAIT_MAX_MIN * 60)"; then
    problems+=("A note has waited $(( ${waiting%.*} / 60 )) minutes to be transcribed.")
  fi
fi

if [ -d "$DATA_DIR" ]; then
  status_file="$DATA_DIR/backup.status"
  if [ ! -f "$status_file" ]; then
    problems+=("No backup has run yet ($status_file is missing).")
  else
    read -r result when step < "$status_file"
    age_h="$(python3 -c "
from datetime import datetime, timezone
print(int((datetime.now(timezone.utc) - datetime.fromisoformat('$when'.replace('Z', '+00:00'))).total_seconds() // 3600))" 2>/dev/null || echo 9999)"
    if [ "$result" != ok ]; then
      problems+=("The last backup failed during: ${step:-unknown step} ($when).")
    elif [ "$age_h" -gt "$BACKUP_MAX_H" ]; then
      problems+=("The last good backup is $age_h hours old.")
    fi
  fi
  used="$(df -P "$DATA_DIR" | awk 'NR == 2 {gsub("%", "", $5); print $5}')"
  if [ -n "$used" ] && [ "$used" -ge "$DISK_MAX_PCT" ]; then
    problems+=("The disk with the data folder is $used% full.")
  fi
fi

if [ "${#problems[@]}" -eq 0 ]; then
  echo "ok: no problems"
  exit 0
fi
printf '%s\n' "${problems[@]}"
exit 1
