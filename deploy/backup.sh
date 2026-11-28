#!/bin/bash
# Nightly backup (SPEC section 4.5): a sqlite3 .backup copy of notes.db and the audio
# folder go to the backup bucket (Backblaze B2, through its S3-compatible API). It signs
# in with a B2 application key that can list and add files but not delete them. The key
# is in deploy/backup.env, readable only by the owner of the data folder.
#
#   deploy/backup.sh                     reads deploy/backup.env (see backup.env.example)
#
# Cron runs it from the crontab of the user who owns the data folder (uid 1000), so
# that SQLite never leaves files that the containers cannot write. deploy/README.md
# has the line to add.
#
# Nothing in the bucket is ever deleted or overwritten for good: the bucket keeps every
# version, and the key cannot delete. Whether audio is kept forever is still open
# (SPEC section 9), so nothing expires.
#
# The result of the last run is written to <data folder>/backup.status, for example
# "ok 2026-11-22T03:30:05Z" or "failed 2026-11-22T03:30:05Z upload of the database".
set -euo pipefail
# Cron starts with a bare PATH, and the AWS CLI installs into /usr/local/bin or, as a
# snap, /snap/bin. Appended, so a PATH set by the caller still wins.
export PATH="$PATH:/usr/local/bin:/snap/bin:/usr/bin:/bin"
HERE="$(cd "$(dirname "$0")" && pwd)"
ENV_FILE="${BACKUP_ENV:-$HERE/backup.env}"
if [ -f "$ENV_FILE" ]; then
  set -a
  # shellcheck source=/dev/null
  . "$ENV_FILE"
  set +a
fi
# The data folder: DATA_DIR from the environment or backup.env, else from deploy/.env,
# where Compose reads it too (that is where a restored folder is switched on), else
# deploy/data. As for Compose, a relative path there is relative to deploy/.
if [ -z "${DATA_DIR:-}" ] && [ -f "$HERE/.env" ]; then
  DATA_DIR="$(sed -n 's/^[[:space:]]*\(export[[:space:]][[:space:]]*\)\{0,1\}DATA_DIR[[:space:]]*=[[:space:]]*//p' \
    "$HERE/.env" | tail -n 1 | tr -d '\r')"
  case "$DATA_DIR" in
    *'$'*) echo "DATA_DIR in $HERE/.env uses a variable. Write the full path there." >&2
           exit 1 ;;
  esac
  # A quoted value ends at its closing quote; otherwise a " #" starts a comment.
  case "$DATA_DIR" in
    \"*) DATA_DIR="${DATA_DIR#\"}"; DATA_DIR="${DATA_DIR%%\"*}" ;;
    \'*) DATA_DIR="${DATA_DIR#\'}"; DATA_DIR="${DATA_DIR%%\'*}" ;;
    *) DATA_DIR="$(printf '%s' "$DATA_DIR" | sed 's/[[:space:]]#.*//; s/[[:space:]]*$//')" ;;
  esac
  case "$DATA_DIR" in ""|/*) ;; *) DATA_DIR="$HERE/$DATA_DIR" ;; esac
fi
DATA_DIR="${DATA_DIR:-$HERE/data}"
[ -d "$DATA_DIR" ] || { echo "The data folder $DATA_DIR does not exist." >&2; exit 1; }
DATA_DIR="$(cd "$DATA_DIR" && pwd)"
BUCKET="${BACKUP_BUCKET:?set BACKUP_BUCKET in backup.env}"
# B2 (or any S3-compatible store) needs its endpoint. Empty means AWS S3 itself.
ENDPOINT=()
[ -n "${BACKUP_ENDPOINT_URL:-}" ] && ENDPOINT=(--endpoint-url "$BACKUP_ENDPOINT_URL")
STATUS="$DATA_DIR/backup.status"
STEP="start"

now() { date -u +%Y-%m-%dT%H:%M:%SZ; }
finish() {
  local code=$?
  rm -rf "${WORK:-}"
  if [ "$code" = 0 ]; then
    echo "ok $(now)" > "$STATUS.tmp"
  else
    echo "failed $(now) $STEP" > "$STATUS.tmp"
    echo "backup failed during: $STEP" >&2
  fi
  mv -f "$STATUS.tmp" "$STATUS"
}
trap finish EXIT

STEP="finding aws and sqlite3"
for tool in aws sqlite3; do
  command -v "$tool" > /dev/null || { echo "$tool is not installed or not on PATH" >&2; exit 1; }
done

STEP="checking the user"
owner="$(stat -c %u "$DATA_DIR" 2>/dev/null || stat -f %u "$DATA_DIR")"
if [ "$(id -u)" != "$owner" ]; then
  echo "Run this as the owner of $DATA_DIR (uid $owner), not as uid $(id -u)." >&2
  exit 1
fi

STEP="copying the database"
WORK="$(mktemp -d)"
# Waits up to 30 s if the API or the worker is writing at that moment.
sqlite3 -cmd ".timeout 30000" "$DATA_DIR/db/notes.db" ".backup '$WORK/notes.db'"
check="$(sqlite3 "$WORK/notes.db" "PRAGMA integrity_check")"
[ "$check" = ok ] || { echo "the copy is damaged: $check" >&2; exit 1; }
notes="$(sqlite3 "$WORK/notes.db" "SELECT COUNT(*) FROM notes")"

STEP="upload of the database"
DAY="$(date -u +%Y-%m-%d)"
aws s3 cp ${ENDPOINT[@]+"${ENDPOINT[@]}"} "$WORK/notes.db" "s3://$BUCKET/db/$DAY/notes.db" --only-show-errors

STEP="upload of the audio"
# No --delete: a note deleted on the server keeps its audio in the bucket.
aws s3 sync ${ENDPOINT[@]+"${ENDPOINT[@]}"} "$DATA_DIR/audio" "s3://$BUCKET/audio" --exclude ".incoming/*" \
  --only-show-errors

STEP="done"
echo "$(now) backed up $notes notes to s3://$BUCKET (db/$DAY/notes.db and audio/)"
