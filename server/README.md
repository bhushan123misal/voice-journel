# Voice diary server

The shared core, the App API, the transcription worker and the MCP server. The design is in
[`../docs/SPEC.md`](../docs/SPEC.md) and the build plan in
[`../docs/phase-1-plan.md`](../docs/phase-1-plan.md).

## Set up

```sh
cd server
uv sync --all-extras                                      # Python 3.12 and all dependencies
uv run python -m diary.worker.fetch_model .models small.en   # once, about 500 MB
```

## Test

```sh
uv run pytest                     # fast tests, no model needed
WHISPER_MODEL_DIR=.models uv run pytest -m slow   # the real model on a test clip
uv run ruff check .
```

## Try it on the laptop

```sh
scripts/dev.sh                          # terminal 1: starts the API and the worker
scripts/try.sh path/to/a-recording.m4a  # terminal 2: uploads it and prints the transcript
```

`dev.sh` downloads the model on its first run and keeps notes in `.localdata` between
runs. Ctrl+C stops it.

To run everything in containers instead, behind Caddy, see
[`../deploy/README.md`](../deploy/README.md).

## Run the parts by hand

Use two terminals. Both read the same settings.

```sh
export DIARY_DATA_DIR="$PWD/.localdata"
export APP_TOKEN="$(openssl rand -hex 32)"     # use the same value in both terminals
export WHISPER_MODEL_DIR="$PWD/.models"

uv run uvicorn diary.api.main:app --port 8000  # terminal 1: the API
uv run python -m diary.worker.main             # terminal 2: the worker
```

Then check everything end to end:

```sh
APP_TOKEN="$APP_TOKEN" scripts/e2e.sh
```

## Settings

| Variable | Used by | Meaning |
|---|---|---|
| `DIARY_DATA_DIR` | API, worker | The data folder. Default `/data` |
| `APP_TOKEN` | API | The bearer token the app sends. At least 32 characters |
| `WHISPER_MODEL` | Worker | `small.en` (default) or `base.en` |
| `WHISPER_MODEL_DIR` | Worker | Folder that holds the downloaded models. Required: the worker never downloads one |
| `WHISPER_THREADS` | Worker | CPU threads for transcription. Default 2 |
| `RATE_LIMIT_PER_MINUTE` | API, MCP server | Requests per minute for each client, then 429. Default 120 |
| `MCP_BASE_URL` | MCP server | Its public address, such as `https://mcp.<domain>` |
| `ALLOWED_GITHUB_USER_ID` | MCP server | The one GitHub account that gets answers, by numeric ID |
| `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET` | MCP server | The GitHub OAuth App |
| `JWT_SIGNING_KEY` | MCP server | Signs the tokens it issues to Claude. At least 32 characters |
| `STORAGE_ENCRYPTION_KEY` | MCP server | Encrypts its sign-in store. At least 32 characters, not the signing key |
| `MCP_STATE_DIR` | MCP server | Where the sign-in store lives. Default `/state` |

The MCP server (`diary.mcp`) runs only in its container, behind Caddy, because the
GitHub sign-in needs its public HTTPS address. See [`../deploy/README.md`](../deploy/README.md).
