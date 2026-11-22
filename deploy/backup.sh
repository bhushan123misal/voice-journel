#!/bin/bash
# Nightly backup (SPEC section 4.5): a sqlite3 .backup copy of notes.db and the audio
# folder go to the S3 bucket. It signs in with the server's EC2 instance role, so no
# AWS keys are stored anywhere.
#
#   BACKUP_BUCKET=<bucket> deploy/backup.sh
#
# Cron runs it from the crontab of the user who owns the data folder (uid 1000), so
# that SQLite never leaves files that the containers cannot write. deploy/README.md
# has the line to add.
#
# Nothing in the bucket is ever deleted or overwritten for good: the bucket keeps
# versions, and the role cannot delete. Whether audio is kept forever is still open
# (SPEC section 9), so nothing expires.
#
# The result of the last run is written to <data folder>/backup.status, for example
# "ok 2026-11-22T03:30:05Z" or "failed 2026-11-22T03:30:05Z upload of the database".
set -euo pipefail
# Cron starts with a bare PATH, and the AWS CLI installs into /usr/local/bin. Appended,
# so a PATH set by the caller still wins.
export PATH="$PATH:/usr/local/bin:/usr/bin:/bin"
HERE="$(cd "$(dirname "$0")" && pwd)"
DATA_DIR="$(cd "${DATA_DIR:-$HERE/data}" && pwd)"
BUCKET="${BACKUP_BUCKET:?set BACKUP_BUCKET to the bucket name}"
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
aws s3 cp "$WORK/notes.db" "s3://$BUCKET/db/$DAY/notes.db" --only-show-errors

STEP="upload of the audio"
# No --delete: a note deleted on the server keeps its audio in the bucket.
aws s3 sync "$DATA_DIR/audio" "s3://$BUCKET/audio" --exclude ".incoming/*" --only-show-errors

STEP="done"
echo "$(now) backed up $notes notes to s3://$BUCKET (db/$DAY/notes.db and audio/)"
