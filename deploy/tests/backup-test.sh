#!/bin/bash
# Tests backup.sh and restore.sh against a fake S3 folder (no AWS account needed).
#
#   deploy/tests/backup-test.sh
#
# Makes a data folder with real notes, backs it up, restores it into a new folder and
# checks the restore. Then checks that a damaged audio file and a non-empty target are
# caught. Needs sqlite3, and uv for the server's Python.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
DEPLOY="$HERE/.."
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
export FAKE_S3="$WORK/s3" BACKUP_BUCKET=diary-test
mkdir -p "$WORK/bin" "$FAKE_S3/$BACKUP_BUCKET"
ln -s "$HERE/fake-aws" "$WORK/bin/aws"
export PATH="$WORK/bin:$PATH"

fail() { echo "FAIL: $*"; exit 1; }
ok() { echo "ok: $*"; }

# A data folder with three notes, as the API and the worker leave it.
(cd "$DEPLOY/../server" && uv run --quiet python - "$WORK/data" <<'EOF'
import hashlib, os, sys, uuid
from pathlib import Path
from diary.core import lifecycle
from diary.core.db import connect
from diary.core.migrate import migrate

data = Path(sys.argv[1])
conn = connect(data / "db" / "notes.db")
migrate(conn)
for n, text in enumerate(["I'm at the gym.", "Bench 45 kg for 3 reps.", "Called mom."]):
    note_id = str(uuid.uuid4())
    audio = data / "audio" / "2026" / "11" / f"{note_id}.m4a"
    audio.parent.mkdir(parents=True, exist_ok=True)
    body = os.urandom(2000 + n)
    audio.write_bytes(body)
    now = f"2026-11-22T0{n}:00:00.000Z"
    lifecycle.insert_pending(conn, id=note_id, recorded_at=now, timezone="Asia/Kolkata",
                             local_date="2026-11-22", duration_ms=3000,
                             audio_path=audio.relative_to(data).as_posix(),
                             audio_bytes=len(body),
                             audio_sha256=hashlib.sha256(body).hexdigest(), now=now)
    lifecycle.claim(conn, now)
    lifecycle.finish(conn, note_id, text, "small.en", now)
(data / "audio" / ".incoming").mkdir()
(data / "audio" / ".incoming" / "half.part").write_bytes(b"partial upload")
# The API keeps a connection open while it runs; the backup must work alongside it.
EOF
)

# The settings come from a backup.env file, as on the server, with a B2-style endpoint.
cat > "$WORK/backup.env" <<ENV
BACKUP_BUCKET=$BACKUP_BUCKET
BACKUP_ENDPOINT_URL=https://s3.eu-central-003.backblazeb2.com
ENV
unset BACKUP_BUCKET
BACKUP_ENV="$WORK/backup.env" DATA_DIR="$WORK/data" "$DEPLOY/backup.sh" > "$WORK/backup.log"
export BACKUP_BUCKET=diary-test BACKUP_ENDPOINT_URL=https://s3.eu-central-003.backblazeb2.com
grep -q '^ok ' "$WORK/data/backup.status" || fail "backup.status says: $(cat "$WORK/data/backup.status")"
ok "backup ran: $(tail -n 1 "$WORK/backup.log")"
[ -f "$FAKE_S3/$BACKUP_BUCKET/db/$(date -u +%Y-%m-%d)/notes.db" ] || fail "no database copy"
[ "$(find "$FAKE_S3/$BACKUP_BUCKET/audio" -name '*.m4a' | wc -l | tr -d ' ')" = 3 ] ||
  fail "not every audio file was uploaded"
[ ! -e "$FAKE_S3/$BACKUP_BUCKET/audio/.incoming" ] || fail "half-finished uploads were copied"
ok "the bucket has the database copy and the three audio files, and no .incoming"

"$DEPLOY/restore.sh" "$WORK/restored" > "$WORK/restore.log" || fail "restore: $(cat "$WORK/restore.log")"
ok "restore drill: $(tail -n 1 "$WORK/restore.log")"
diff <(sqlite3 "$WORK/data/db/notes.db" "SELECT id, status, transcript_original FROM notes ORDER BY id") \
     <(sqlite3 "$WORK/restored/db/notes.db" "SELECT id, status, transcript_original FROM notes ORDER BY id") ||
  fail "the restored notes differ"
[ "$(sqlite3 "$WORK/restored/db/notes.db" "SELECT COUNT(*) FROM notes_fts WHERE notes_fts MATCH 'bench'")" = 1 ] ||
  fail "the search index was not restored"
ok "the restored database has the same notes, and search works"

if "$DEPLOY/restore.sh" "$WORK/restored" > /dev/null 2>&1; then fail "restored into a non-empty folder"; fi
ok "restore refuses a folder that is not empty"

victim="$(find "$FAKE_S3/$BACKUP_BUCKET/audio" -name '*.m4a' | head -n 1)"
printf 'damaged' >> "$victim"
if "$DEPLOY/restore.sh" "$WORK/restored-2" > "$WORK/bad.log" 2>&1; then fail "a damaged audio file was not noticed"; fi
grep -q 'does not match its SHA-256' "$WORK/bad.log" || fail "unexpected: $(cat "$WORK/bad.log")"
ok "restore notices a damaged audio file"

chmod 000 "$WORK/data/db"
if BACKUP_ENV="$WORK/backup.env" DATA_DIR="$WORK/data" "$DEPLOY/backup.sh" > /dev/null 2>&1; then
  fail "a failed backup reported success"
fi
chmod 755 "$WORK/data/db"
grep -q '^failed .* copying the database' "$WORK/data/backup.status" ||
  fail "backup.status says: $(cat "$WORK/data/backup.status")"
ok "a failed backup is recorded: $(cat "$WORK/data/backup.status")"

# After a restore, deploy/.env points Compose at the new folder. The backup must follow
# it. A copy of the script sits next to its own .env, so the real deploy/ is untouched.
mkdir -p "$WORK/deploy-copy" "$WORK/data-2"
cp "$DEPLOY/backup.sh" "$WORK/deploy-copy/"
cp -R "$WORK/data/db" "$WORK/data/audio" "$WORK/data-2/"
for line in "DATA_DIR=../data-2" "DATA_DIR=\"$WORK/data-2\"" "DATA_DIR=$WORK/data-2   # restored" \
            "DATA_DIR=\"$WORK/data-2\"  # restored" "DATA_DIR='../data-2'" \
            "export DATA_DIR=../data-2"; do
  printf 'COMPOSE_PROJECT_NAME=diary\n%s\n' "$line" > "$WORK/deploy-copy/.env"
  rm -f "$WORK/data-2/backup.status"
  (unset DATA_DIR; BACKUP_ENV="$WORK/backup.env" "$WORK/deploy-copy/backup.sh" > /dev/null) ||
    fail "the backup failed with $line in .env"
  grep -q '^ok ' "$WORK/data-2/backup.status" 2>/dev/null ||
    fail "with $line in .env, the backup did not use data-2"
done
ok "the backup follows DATA_DIR in deploy/.env (relative, quoted, with a comment)"

printf 'DATA_DIR=%s\n' "$WORK/gone" > "$WORK/deploy-copy/.env"
if (unset DATA_DIR; BACKUP_ENV="$WORK/backup.env" "$WORK/deploy-copy/backup.sh" > "$WORK/gone.log" 2>&1); then
  fail "a missing data folder was not noticed"
fi
grep -q 'does not exist' "$WORK/gone.log" || fail "unexpected: $(cat "$WORK/gone.log")"
ok "a missing data folder is reported"

printf 'DATA_DIR=${HOME}/diary\n' > "$WORK/deploy-copy/.env"
if (unset DATA_DIR; BACKUP_ENV="$WORK/backup.env" "$WORK/deploy-copy/backup.sh" > "$WORK/var.log" 2>&1); then
  fail "a DATA_DIR with a variable was used"
fi
grep -q 'uses a variable' "$WORK/var.log" || fail "unexpected: $(cat "$WORK/var.log")"
ok "a DATA_DIR with a variable is refused, not guessed"

printf '\nAll backup checks passed.\n'
