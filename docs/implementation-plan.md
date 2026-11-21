# Implementation plan

This plan builds the design in [`SPEC.md`](SPEC.md) phase by phase. If the plan
disagrees with the spec, the spec wins.

How to use it:

- Do the phases in order, and the steps inside a phase in order.
- A phase is finished only when every "Done when" box has been ticked by a real test.
- If a step needs something the spec does not describe, stop and ask me.

## Before Phase 1

### Decisions I owe

| Decision | Spec section | Needed before |
|---|---|---|
| AWS or a cheaper VPS | 9 | Step 1.7 (first deploy) |
| Domain name | 9 | Step 1.7 |
| How I log in to the server | 10.2 | Step 1.7 |
| Sign-in provider: GitHub or Google | 9 | Step 2.1 |
| Which credential Claude Code uses | 10.3 | Step 2.6 |
| Whether audio is kept forever | 9 | Not blocking. Until I decide, backups expire nothing |
| What sends the monitoring emails | 10.1 | Step 5.2 |

### Accounts

- AWS, or the VPS provider if I choose one.
- A domain registrar that also hosts the DNS records.
- GitHub, for the OAuth app that the sign-in uses.
- A Claude plan that allows custom connectors.
- An Apple ID, to install the app on my iPhone.

### Tools on my laptop

Checked on 2026-11-22 (Apple Silicon Mac).

| Tool | Status | Needed for |
|---|---|---|
| git, Python, uv, Xcode command line tools | Installed | Everything |
| Docker (Docker Desktop or similar) | Missing | Phase 1: running the server locally |
| Node.js | Missing | Phase 3: the Expo app |
| Xcode (the full app) | Missing | Phase 3: building the app on my laptop |

## Repository layout

```
docs/      SPEC.md, architecture.md, implementation-plan.md
server/    one Python project (uv) with four packages
  core/    settings, database, migrations, note lifecycle
  api/     FastAPI app
  worker/  transcription loop
  mcp/     FastMCP server
  tests/
deploy/    compose.yaml, Caddyfile, backup script, one env example per container
app/       Expo project
```

The note lifecycle lives only in `core/`. The API and the worker both call it, so the
rules of SPEC section 5 exist in exactly one place.

## Choices this plan makes

The spec leaves these to the build. Tell me if any should be different.

1. The data volume is a folder on the server's disk that is mounted into the
   containers. That keeps the `/data/db`-only mount and the nightly backup simple.
2. Caddy keeps its certificates in a small volume of its own, so a restart does not
   request new ones.
3. The app-side Docker network has no outbound internet access. The Claude-side
   network needs it, to reach GitHub.
4. `notes` gets an internal row number, used only to link a note to its search entry.
5. A clip with no speech becomes done with empty text. The app shows "(no speech)",
   and the MCP tools leave it out.
6. `search_notes` returns a short snippet for each match, and `list_notes` shortens
   very long notes. Claude calls `get_note` for the full text. This keeps every
   response under the 30,000-character cap.
7. One upload may be at most 20 MB. A 30-minute clip is about 7 MB.
8. `GET /healthz` needs no token and returns no note data.
9. The Record screen shows how many clips are waiting to upload, and Settings lists
   the parked clips.
10. Images are built on the server from a checkout of this repository.

## Phase 1: server core

**Goal:** a clip uploaded with `curl` becomes a searchable transcript.

**1.1 Project skeleton**

- A uv project in `server/` pinned to Python 3.12, with ruff and pytest.
- A Compose file that runs the API and the worker on my laptop.

**1.2 Database (`core/`)**

- Migrations are numbered SQL files. The API applies them at start.
- SQLite in WAL mode, with full sync on commit and a busy timeout on every connection.
- Tables as in SPEC section 3. The search index uses the `porter` tokenizer for word forms.
- `local_date` is worked out here. Ship the `tzdata` package, so time zones never
  depend on what the base image contains.
- One function for each lifecycle move: claim, finish, fail, reset at start, retry,
  edit, delete. Each is one transaction. Finish applies only if the note is still
  transcribing.
- Tests for every move. They must cover: two claims never return the same note, the
  third attempt ends in failed, and finishing a deleted note changes nothing.

**1.3 API**

- Every route except `/healthz` checks the bearer APP_TOKEN.
- `POST /notes` streams the upload to a temporary file while hashing it, then:
  - over 20 MB: 413. Bad fields: 422. Does not decode as audio: 400.
  - same id and same hash: 200. Same id and different hash: 409.
  - otherwise it moves the file to `audio/YYYY/MM/<id>.m4a`, inserts the pending
    note, and answers 201 only after both are safely on disk.
- `GET /notes` (by date range, paged), `GET /notes/{id}`, and `GET /notes/{id}/audio`
  with range requests so the app can seek.
- `PATCH /notes/{id}` for done notes only, `DELETE /notes/{id}`, and
  `POST /notes/{id}/retry` for failed notes only.
- `GET /healthz` reports whether the database opens, the age of the worker
  heartbeat, and the age of the oldest unfinished note.

**1.4 Worker**

- The image build downloads small.en and base.en. The container loads them from
  disk and runs with no network.
- Loop: claim, transcribe (English, voice filter on, 8-bit, 2 threads), finish.
  When idle, look for work every 2 seconds.
- An error calls fail. Starting up calls reset at start.
- On a stop signal, hand the current note back without using up an attempt.
- A side thread writes `worker.heartbeat` every 10 seconds.

**1.5 Compose and Caddy**

- Services, networks and mounts as in SPEC section 2.3. The MCP server joins in Phase 2.
- Each container gets only its own env file.
- Caddy routes `api.<domain>` to the API and limits the upload size.
- Container logs rotate.

**1.6 Speed and accuracy test**

- Run it on a temporary server of the planned type, before committing to it. A few
  hours of a t4g.medium cost well under a dollar.
- Use my own voice: clips of 3 seconds, 30 seconds, 5 minutes and 30 minutes,
  recorded in a quiet room and in the gym.
- Write down the transcription time divided by the audio length, the peak memory,
  and the mistakes in numbers and names.
- Choose small.en or base.en (SPEC 10.4) and record the numbers in this file. The
  same numbers feed the AWS-or-VPS decision.
- For scale: faster-whisper's own benchmark transcribes 13 minutes of audio in
  1 min 42 s with the small model, 8-bit, on 8 fast desktop threads. Two ARM cores
  will be several times slower, so a 30-minute note may take many minutes.

**1.7 First deploy**

- Server as in SPEC section 2.3, with a fixed public IP and a firewall open only on
  80 and 443, plus whatever SPEC 10.2 decides.
- DNS: `api.<domain>` points at the server.
- Install Docker, check out the repository, build, start.

**Done when**

- [ ] A real clip sent with `curl` over HTTPS returns 201, and a short clip is done
      with the right text within a minute.
- [ ] The same upload again returns 200. The same id with different bytes returns
      409. A file that is not audio returns 400.
- [ ] Killing the worker in the middle of a clip loses nothing: after the restart
      the note finishes.
- [ ] A clip that always fails ends in failed after three attempts, and retry puts
      it back in the queue.
- [ ] Delete works in every state, including during transcription, and leaves no
      file and no search entry.
- [ ] After an edit, search finds the new text and not the old.
- [ ] The speed test numbers are written down and the model is chosen.

## Phase 2: Claude connection

_In progress: these steps are being checked against the current Claude and FastMCP
documentation._

## Phase 3: recording app

_In progress: these steps are being checked against the current Expo documentation._

## Phase 4: notes in the app

**Goal:** I can see, play, correct and delete my notes on the phone.

**4.1 Notes list**

- Notes grouped by `local_date`, newest day first, with each note's time and status.
- Clips still waiting on the phone appear in the list too, so today is complete
  even when I am offline.
- Pull to refresh, and load older days on scroll.

**4.2 Note detail**

- Play the audio from `GET /notes/{id}/audio`.
- Edit the text of a done note (`PATCH`). Delete a note in any state (`DELETE`),
  after a confirmation.

**4.3 Check against Claude**

- Compare the app's list for one day with Claude's answer for the same day.

**Done when**

- [ ] I correct a note in the app, ask Claude, and get the corrected text.
- [ ] I delete a note in the app, and Claude can no longer find it. Its audio file
      is gone from the server.
- [ ] The app's list for today matches what Claude reports for today. This also
      holds for notes recorded with the phone set to another time zone.

## Phase 5: daily-use polish

**5.1 Retry**

- A failed note shows a retry button, which calls `POST /notes/{id}/retry`
  (SPEC 10.5 assumes this is what "retry" means).

**5.2 Monitoring email alerts**

- Blocked on SPEC 10.1: decide what sends the emails first.
- Alert when: `/healthz` fails from outside, the worker heartbeat is stale, a note
  has waited too long, last night's backup did not succeed, or the disk is nearly full.

**5.3 Vocabulary file**

- A list of names and terms (exercises, people, places) that the worker gives to
  Whisper as a hint.
- The spec does not say where this file lives or how I edit it. Ask before building.

**5.4 Rate limits**

- Limit requests per minute on the API and on the MCP server.
- Caddy needs an extra module for this. Limiting inside the two Python apps avoids that.

**Done when**

- [ ] A failed note can be retried from the app.
- [ ] Stopping the worker for a test produces an alert email.
- [ ] A name that Whisper used to get wrong comes out right after it is added to
      the vocabulary file.
- [ ] A burst of requests is answered with 429, and the app's queue recovers by itself.

## Phase 6: later

Not planned yet. One warning from SPEC 10.6: Claude write tools would break the rule
that the MCP server cannot write, so that item needs a redesign before any work starts.

## Risks to test early

| Risk | Where it is tested |
|---|---|
| The Claude connector sign-in does not work end to end | Step 2.1, before any real tool is built |
| Whisper is too slow, or wrong on short noisy clips | Step 1.6 |
| A read-only mount does not work with SQLite's WAL mode | Step 2.2 |
| iOS stops uploads when the app is in the background | Step 3.5 |
| The lock-screen trigger cannot be built in Expo | Step 3.7 |

## Configuration and secrets

Each container receives only its own rows.

_In progress: the table follows once Phase 2 is written._
