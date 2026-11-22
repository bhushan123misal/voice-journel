#!/bin/bash
# Run the voice diary server on this laptop: the API and the worker together.
#
#   cd server && scripts/dev.sh        Ctrl+C stops both
#
# Notes are kept in server/.localdata between runs. The access token is created on
# the first run and saved in server/.localdata/dev-token.
set -euo pipefail
cd "$(dirname "$0")/.."

export DIARY_DATA_DIR="${DIARY_DATA_DIR:-$PWD/.localdata}"
export WHISPER_MODEL_DIR="${WHISPER_MODEL_DIR:-$PWD/.models}"
export WHISPER_MODEL="${WHISPER_MODEL:-small.en}"
PORT="${PORT:-8000}"

mkdir -p "$DIARY_DATA_DIR"
TOKEN_FILE="$DIARY_DATA_DIR/dev-token"
[ -s "$TOKEN_FILE" ] || (umask 077 && openssl rand -hex 32 > "$TOKEN_FILE")  # only I can read it
export APP_TOKEN="$(cat "$TOKEN_FILE")"

uv sync --all-extras -q
if [ ! -d "$WHISPER_MODEL_DIR/$WHISPER_MODEL" ]; then
  echo "Downloading the $WHISPER_MODEL model once (about 500 MB)..."
  uv run python -m diary.worker.fetch_model "$WHISPER_MODEL_DIR" "$WHISPER_MODEL"
fi

uv run uvicorn diary.api.main:app --port "$PORT" --log-level warning &
API=$!
uv run python -m diary.worker.main &
WORKER=$!
trap 'kill "$API" "$WORKER" 2>/dev/null; wait 2>/dev/null; echo "Stopped."' EXIT

for _ in $(seq 1 60); do
  curl -s -o /dev/null "http://127.0.0.1:$PORT/v1/healthz" && break
  sleep 0.5
done

cat <<MSG

  Voice diary server is running at http://127.0.0.1:$PORT/v1
  Press Ctrl+C here to stop it.

  To try it, open another terminal and run, from the server folder:
    scripts/try.sh path/to/a-recording.m4a

MSG
wait
