# Voice diary

A personal voice diary. An iPhone app records short push-to-talk notes and uploads
them to my own server, which transcribes them with Whisper. Claude reads the notes
through a read-only MCP connector.

## Sources of truth

- `docs/SPEC.md` is the source of truth. `docs/architecture.md`,
  `docs/implementation-plan.md` and `docs/phase-1-plan.md` follow it.
- If a change is ambiguous or contradicts the spec, stop and ask. Do not resolve the
  open questions in SPEC section 9.
- Do not add components, ports or flows that the spec does not describe.

## Rules the code must keep

Every review checks these.

1. A note's status changes only in `server/diary/core/lifecycle.py`, and each move is
   one transaction. An attempt is counted when a note is claimed. The third failure
   makes the note failed. Retry sets attempts back to 0. Finish applies only if the
   note is still transcribing, so a deleted note stays deleted.
2. The app side and the Claude side meet only at `notes.db`. The MCP server opens the
   database read-only, mounts only `/data/db`, and never sees audio.
3. Every API route except `GET /v1/healthz` needs the bearer `APP_TOKEN`, compared in
   constant time. `/healthz` returns no note data.
4. Uploads are idempotent: 201 for a new note, 200 for the same id and bytes, 409 for
   the same id with different bytes. The answer goes out only after the file and the
   row are safely on disk.
5. Days are `local_date`, the date where the note was recorded. Never use the
   server's time zone or a fixed home time zone.
6. In production the worker has no network. It loads models from disk
   (`WHISPER_MODEL_DIR`) and never depends on a download at run time.
7. Search input is plain words, never FTS5 syntax.
8. No secrets in the repository: no tokens, keys or real env files.

## Working in `server/`

```sh
uv sync --all-extras
uv run pytest                                    # fast tests
WHISPER_MODEL_DIR=.models uv run pytest -m slow  # real model; download it first (README)
uv run ruff check .
```

- `av` stays below version 19, because faster-whisper 1.2 needs it.
- `scripts/e2e.sh` checks a running API and worker end to end.

## Working in `deploy/`

- `compose.yaml` must keep SPEC section 2.3: only Caddy has public ports, the API is
  only on the app-side network, the worker has `network_mode: none`, the MCP server
  mounts only `/data/db` read-only, and each container reads only its own env file.
- `./check.sh` checks a running stack: end to end through Caddy, no network for the
  worker, and a read-only MCP server that asks for a sign-in.
- `deploy/backup.env` on the server holds the B2 backup key. Like every real env file
  it is gitignored; only `*.env.example` files are committed (rule 8).

## Working in `app/`

- Expo SDK 58. Add libraries only with `npx expo install`, and only those in SPEC 2.2;
  ask before any other. Two more are there because spec items need them:
  `expo-asset` (a required peer of expo-audio) and `expo-dev-client` (the development
  build). Adding them to the list in SPEC 2.2 is for me to approve.
- The upload queue follows SPEC 2.2 exactly: delete the local file only after 201 or
  200, park on 400/409/413/415/422, retry everything else forever.
- `npx tsc --noEmit`, `npx eslint src` and `npx jest` must pass (`app/README.md` has
  the PATH line for Homebrew's `node@24`, and a Docker command for a Mac without
  Node).
