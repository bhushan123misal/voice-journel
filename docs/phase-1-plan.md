# Phase 1 plan: server core

This is the detailed plan for Phase 1 of [`implementation-plan.md`](implementation-plan.md).
It uses the same step numbers (1.1 to 1.7). If it disagrees with [`SPEC.md`](SPEC.md),
the spec wins.

**Goal:** a clip uploaded with `curl` becomes a searchable transcript.

## What can start when

| Steps | Where they run | Blocked on |
|---|---|---|
| 1.1 to 1.4 | My laptop, with uv only | Nothing |
| 1.5 | My laptop, in containers | Installing Docker |
| 1.6 | The CAX11, in its first hours | A Hetzner account, and my own test recordings |
| 1.7 | The real server | Nothing: decided on 2026-11-23 (Hetzner, DuckDNS, SSH keys) |

Steps 1.1 to 1.4 need no decision from me. The first run of the worker downloads the
Whisper model (about 500 MB) to the laptop once.

## Choices this plan makes

The spec leaves these open. Tell me if any should be different.

1. The Python code sits under one package named `diary`, so imports read
   `diary.core`, `diary.api` and `diary.worker`.
2. "Oldest pending note" means oldest by arrival at the server (`created_at`).
3. The API never shows file paths. A note's audio is reached only through
   `GET /notes/{id}/audio`.
4. An edit must contain some text. Clearing a transcript is not an edit.
5. Tests use speech made with the Mac's `say` command. My real voice is needed only
   for the speed and accuracy test in step 1.6.

## 1.1 Project skeleton

```
server/
  pyproject.toml        Python 3.12; dependency groups: api, worker, dev
  diary/
    core/               settings, database, migrations, lifecycle, time helpers
    api/                FastAPI app
    worker/             transcription loop
  tests/
    fixtures/           two or three short .m4a clips
deploy/                 added in step 1.5
```

- uv installs Python 3.12 and the dependencies. ruff checks style, pytest runs tests.
- Settings come from environment variables: the data folder, `APP_TOKEN`,
  `WHISPER_MODEL`, the model folder.

**Check:** `uv run pytest` and `uv run ruff check` both pass on an empty project.

## 1.2 Database and lifecycle (`diary.core`)

### Schema (migration 0001)

```sql
CREATE TABLE notes (
  seq                 INTEGER PRIMARY KEY,   -- internal row number, links to the search entry
  id                  TEXT NOT NULL UNIQUE,  -- UUID v4 from the app
  recorded_at         TEXT NOT NULL,         -- UTC
  timezone            TEXT NOT NULL,         -- IANA name
  local_date          TEXT NOT NULL,         -- YYYY-MM-DD at the place of recording
  duration_ms         INTEGER NOT NULL,
  audio_path          TEXT NOT NULL,         -- relative to the data folder
  audio_bytes         INTEGER NOT NULL,
  audio_sha256        TEXT NOT NULL,
  status              TEXT NOT NULL CHECK (status IN ('pending','transcribing','done','failed')),
  transcript_original TEXT,
  transcript_edited   TEXT,
  model               TEXT,
  attempts            INTEGER NOT NULL DEFAULT 0,
  last_error          TEXT,
  claimed_at          TEXT,
  created_at          TEXT NOT NULL,
  updated_at          TEXT NOT NULL
);
CREATE INDEX notes_status_created ON notes (status, created_at);
CREATE INDEX notes_local_date ON notes (local_date, recorded_at);
CREATE VIRTUAL TABLE notes_fts USING fts5 (text, tokenize = 'porter unicode61');
```

- Migrations are numbered SQL files. The database remembers the last one applied.
- Every connection uses WAL mode, full sync on commit, and a 5-second busy timeout.
- `local_date` is worked out from `recorded_at` and `timezone` when the note is stored.

### Lifecycle moves

Each move is one function and one transaction. Nothing else in the code changes a
note's status.

| Move | From | To | Details |
|---|---|---|---|
| claim | pending | transcribing | Oldest first. Adds 1 to attempts. One SQL statement, so two claims can never get the same note |
| finish | transcribing | done | Saves the transcript and model, writes the search entry. Does nothing if the note is gone or no longer transcribing |
| fail | transcribing | pending, or failed on attempt 3 | Saves the error message |
| reset at start | transcribing | pending, or failed on attempt 3 | Applied to every transcribing note when the worker starts |
| retry | failed | pending | Sets attempts to 0 and clears the error |
| edit | done | done | Saves the edited text and updates the search entry |
| delete | any | gone | Removes the row and the search entry, and returns the audio path so the caller can remove the file |

**Check:** tests for every move, including:

- Two claims in a row return two different notes, and a third returns nothing.
- A note that fails three times ends in failed. Retry makes it pending with attempts 0.
- Finish after delete changes nothing and leaves no search entry.
- After an edit, searching finds the new words and not the old ones.
- Searching "bench" finds a note that says "benched".
- A note recorded at 23:30 in one time zone gets that zone's date, not the UTC date.

## 1.3 API (`diary.api`)

Base path `/v1`. Every route except `/healthz` requires `Authorization: Bearer <APP_TOKEN>`
and answers 401 without it.

- The token is checked before any of the request body is read, so an upload without a
  token is never stored, even briefly.
- A whole request body may be at most 21 MB (the audio plus the form). The limit counts
  bytes as they arrive, so it also holds when no Content-Length is sent.
- FastAPI's automatic documentation pages (`/docs`, `/redoc`, `/openapi.json`) are off.

### Upload: `POST /notes`

Multipart form with these parts:

| Part | Rule |
|---|---|
| `id` | UUID v4 |
| `recorded_at` | ISO 8601 time with offset; stored as UTC |
| `timezone` | A valid IANA name |
| `duration_ms` | 500 to 1,800,000 (30 minutes), with 2 seconds of slack at the top |
| `audio` | The .m4a file, at most 20 MB |

What the API does, in order:

1. Streams the file to a temporary file inside the data folder, hashing as it goes.
   Over 20 MB of audio, or a body over 21 MB: 413.
2. Checks the fields. Any bad field: 422.
3. Looks up the id. Same hash: 200 with the stored note. Different hash: 409.
4. Checks that the file decodes as audio. If not: 400.
5. Forces the file to disk, moves it to `audio/YYYY/MM/<id>.m4a` (year and month of
   `recorded_at` in UTC), and inserts the note as pending.
6. Answers 201 with the note.

If two uploads of the same id arrive together, the database lets only one insert
win; the other is answered by step 3. Leftover temporary files are removed at start.

### Other routes

| Route | Success | Other answers |
|---|---|---|
| `GET /notes?start_date&end_date&limit&cursor` | 200: `{notes, next_cursor}`, newest first, filtered on `local_date` | 422 bad dates |
| `GET /notes/{id}` | 200: the note | 404 |
| `GET /notes/{id}/audio` | 200 or 206: the file, with range requests | 404 |
| `PATCH /notes/{id}` with `{"text": "..."}` | 200: the note | 404; 409 if not done; 422 if empty |
| `DELETE /notes/{id}` | 204 | 404 |
| `POST /notes/{id}/retry` | 200: the note | 404; 409 if not failed |
| `GET /healthz` (no token) | 200: database ok, heartbeat age, age of the oldest unfinished note | 503 if the database cannot be opened |

A note in every answer has: id, recorded_at, timezone, local_date, duration_ms,
status, text (the effective text), edited (true or false), attempts, last_error,
created_at, updated_at.

**Check:** API tests for every row above, plus:

- Upload answers 201, then 200 for the same bytes, then 409 for different bytes.
- A text file renamed to .m4a gets 400 and leaves no file behind.
- A wrong or missing token gets 401 on every route except `/healthz`.
- Delete removes the audio file from disk.

## 1.4 Worker (`diary.worker`)

- A small "transcriber" interface with two versions: the real one (faster-whisper,
  English, voice filter on, 8-bit, 2 threads) and a fake one for tests.
- The model is loaded once at start from a local folder (`WHISPER_MODEL_DIR`). Without
  that folder the worker refuses to start. Nothing is ever downloaded while it runs.
- Loop: claim, transcribe, finish. With nothing to do, wait 2 seconds and look again.
- Any error during transcription calls fail. The note gets a short message without file
  paths; the full error goes to the worker log.
- A locked or busy database is retried for a few seconds. If it stays unavailable, the
  worker exits, Docker restarts it, and the reset at start recovers the note.
- At start: reset every transcribing note.
- On a stop signal: the worker finishes the current segment. If that was the last one,
  the transcript is saved as usual. Otherwise it calls fail on the note, so the attempt
  counts as SPEC section 5 requires, and exits.
- Delete removes the audio file only if no note uses it any more, so a note that the
  phone re-sends right after a delete keeps its new file.
- A side thread writes the time to `worker.heartbeat` every 10 seconds.

**Check:**

- With the fake transcriber: a pending note becomes done; an error sends it back to
  pending, and to failed the third time; a note deleted mid-job stays deleted.
- With the real model (one slow test): a `say` clip of "bench forty five kilos for
  three reps" comes back with those words.
- **Laptop end-to-end:** run the API and the worker as two processes, upload a clip
  with `curl`, and watch `GET /notes/{id}` go from pending to done. Then search for
  a word from it.

## 1.5 Compose and Caddy

Needs Docker on the laptop.

- One Dockerfile for the API and one for the worker. The worker's build downloads
  small.en and base.en into the image.
- `deploy/compose.yaml`: Caddy, API and worker. The API joins the app-side network.
  The worker has `network_mode: none`. Both mount the data folder at `/data`.
- Each container reads only its own env file. Examples are checked in; real ones are not.
- The worker gets a stop grace period of 60 seconds, so it can finish the segment it is
  on before Docker kills it.
- `deploy/Caddyfile`: `api.<domain>` to the API, with a 25 MB request limit.
- Container logs rotate.

**Check:** the laptop end-to-end test from 1.4 passes against the containers, and
from inside the worker container no network address can be reached.

**Result (2026-11-22, laptop, OrbStack):** `deploy/check.sh` passes: the end-to-end
test through Caddy over HTTPS, then no way out from the worker (it has only a loopback
interface) or from the API. The same probe on the Claude-side network does reach the
internet, so the probe works. Caddy refuses a 26 MB body and the API a 21.5 MB one.
Stopping the worker in the middle of a 93-second clip took 2 seconds, and the note went
back to pending with the attempt counted. Killing it outright left the note
transcribing, and the restart reset it. Both times the note then finished.

## 1.6 Speed and accuracy test

Needs the Hetzner server and my recordings.

- I record about ten clips with my phone's voice recorder: a few seconds, 30 seconds,
  5 minutes and 30 minutes, in a quiet room and in the gym, with numbers and names.
- On the new CAX11, run the worker image on the clips before going further. If it is
  too slow, delete the server: it is billed by the hour.
- Write a results table into this file: clip length, transcription time, peak
  memory, and the mistakes.
- Choose small.en or base.en from those numbers.

**Check:** the table is filled in and the model choice is written down.

## 1.7 First deploy

Needs the Hetzner account and the DuckDNS name.

- Server as in SPEC section 2.3: a CAX11, a Hetzner Cloud Firewall open on 22, 80 and
  443 only, and SSH with my key only (`deploy/server-setup.sh`).
- The DuckDNS name points at it. Repository checked out, images built, stack started.
- A long random `APP_TOKEN` is generated on the server and never committed.

**Check:** every "Done when" box of Phase 1 in `implementation-plan.md`, run against
the real server over HTTPS.

## Suggested commits

One commit per step, each with its tests passing: 1.1 skeleton, 1.2 database and
lifecycle, 1.3 API, 1.4 worker, 1.5 containers, 1.6 results, 1.7 deploy notes.
