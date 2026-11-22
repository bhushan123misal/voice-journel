#!/bin/bash
# Rebuild a data folder from the backup bucket alone (the restore drill of step 3.1).
#
#   BACKUP_BUCKET=<bucket> deploy/restore.sh <new empty folder> [YYYY-MM-DD]
#
# For Backblaze B2 also set BACKUP_ENDPOINT_URL, and AWS_ACCESS_KEY_ID and
# AWS_SECRET_ACCESS_KEY to a key that can read the bucket (not the backup key).
#
# It takes the database copy of that day (the newest one by default) and all the
# audio, then checks the result: the database is intact, and every note's audio file
# is there with the right SHA-256. It needs a key that can read the bucket; the
# server's backup key can only add to it.
#
# To use the result, stop the stack, point DATA_DIR at the folder (in deploy/.env)
# and start the stack again.
set -euo pipefail
TARGET="${1:?usage: restore.sh <new empty folder> [YYYY-MM-DD]}"
BUCKET="${BACKUP_BUCKET:?set BACKUP_BUCKET to the bucket name}"
DAY="${2:-}"
ENDPOINT=()
[ -n "${BACKUP_ENDPOINT_URL:-}" ] && ENDPOINT=(--endpoint-url "$BACKUP_ENDPOINT_URL")

if [ -e "$TARGET" ] && [ -n "$(ls -A "$TARGET")" ]; then
  echo "$TARGET is not empty. Restore into a new folder." >&2
  exit 1
fi

if [ -z "$DAY" ]; then
  DAY="$(aws s3 ls ${ENDPOINT[@]+"${ENDPOINT[@]}"} "s3://$BUCKET/db/" | awk '$1 == "PRE" {print $2}' | tr -d / | sort | tail -n 1)"
  [ -n "$DAY" ] || { echo "No database copies in s3://$BUCKET/db/" >&2; exit 1; }
fi
echo "Restoring the database copy of $DAY and all audio from s3://$BUCKET"

mkdir -p "$TARGET/db" "$TARGET/audio"
aws s3 cp ${ENDPOINT[@]+"${ENDPOINT[@]}"} "s3://$BUCKET/db/$DAY/notes.db" "$TARGET/db/notes.db" --only-show-errors
aws s3 sync ${ENDPOINT[@]+"${ENDPOINT[@]}"} "s3://$BUCKET/audio" "$TARGET/audio" --only-show-errors

check="$(sqlite3 "$TARGET/db/notes.db" "PRAGMA integrity_check")"
[ "$check" = ok ] || { echo "The database copy is damaged: $check" >&2; exit 1; }

missing=0
checked=0
while IFS='|' read -r id path sha; do
  checked=$((checked + 1))
  file="$TARGET/$path"
  if [ ! -f "$file" ]; then
    echo "missing audio for note $id: $path" >&2
    missing=$((missing + 1))
  elif [ "$(shasum -a 256 "$file" | cut -d ' ' -f 1)" != "$sha" ]; then
    echo "audio for note $id does not match its SHA-256: $path" >&2
    missing=$((missing + 1))
  fi
done < <(sqlite3 "$TARGET/db/notes.db" "SELECT id, audio_path, audio_sha256 FROM notes")

if [ "$missing" != 0 ]; then
  echo "Restored, but $missing of $checked notes have no good audio file." >&2
  echo "A note deleted while that night's backup ran can cause this: it is in the" >&2
  echo "database copy, but its audio was gone before the sync. Check the notes above." >&2
  exit 1
fi
echo "Restored $checked notes into $TARGET. The database is intact and every audio file matches."
