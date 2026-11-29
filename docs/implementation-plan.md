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
| ~~AWS or a cheaper VPS~~ Decided: Hetzner CAX11 | 9 | Step 1.7 (first deploy) |
| ~~Domain name~~ Decided: a free DuckDNS name | 9 | Step 1.7 |
| ~~How I log in to the server~~ Decided: SSH with a key only | 10.2 | Step 1.7 |
| ~~Sign-in provider: GitHub or Google~~ Decided: GitHub | 9 | Step 2.1 |
| How the MCP server's outbound limit is enforced | 10.10 | Step 2.1 |
| Which credential Claude Code uses | 10.3 | Step 2.6 |
| ~~Apple Developer Program or reinstalling every 7 days~~ Decided: free Apple ID | 10.9 | Step 3.2 |
| Whether audio is kept forever | 9 | Not blocking. Until I decide, backups expire nothing |
| ~~What sends the monitoring emails~~ Decided: GitHub Actions | 10.1 | Step 5.2 |

The decided rows were settled on 2026-11-23, when I asked for the lowest cost (SPEC
section 9 and change 25).

### Accounts

- Hetzner Cloud, for the server.
- DuckDNS (sign in with GitHub), for the free name.
- Backblaze B2, for the backups. The first 10 GB are free.
- GitHub, for the OAuth app that the sign-in uses, and for the monitoring job.
- Claude. Every plan can add custom connectors; the free plan is limited to one.
- Apple. A free Apple ID: installs from Xcode expire after 7 days, then I reinstall.

### Tools on my laptop

Checked on 2026-11-29 (Apple Silicon Mac).

| Tool | Status | Needed for |
|---|---|---|
| git, Python, uv, Xcode command line tools | Installed | Everything |
| Docker (OrbStack) | Installed | Phase 1: running the server locally |
| Node.js 24 and CocoaPods (Homebrew `node@24`, `cocoapods`) | Installed 2026-11-29 | Phase 3: the Expo app and its iOS build |
| Xcode 26.4 or later (the full app) | Missing | Phase 3: building the app on my laptop |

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
2. The app-side Docker network has no outbound internet access. The Claude-side
   network needs it, to reach GitHub and claude.ai.
3. `notes` gets an internal row number, used only to link a note to its search entry.
4. A clip with no speech becomes done with empty text. The app shows "(no speech)",
   and the MCP tools leave it out.
5. `search_notes` returns a short snippet for each match, and `list_notes` shortens
   very long notes. Claude calls `get_note` for the full text. This keeps every
   response under the 30,000-character cap.
6. One upload may be at most 20 MB. A 30-minute clip is about 7 MB.
7. `GET /healthz` needs no token and returns no note data.
8. The Record screen shows how many clips are waiting to upload, and Settings lists
   the parked clips.
9. Images are built on the server from a checkout of this repository.

## Phase 1: server core

**Goal:** a clip uploaded with `curl` becomes a searchable transcript.

The detailed version of this phase is in [`phase-1-plan.md`](phase-1-plan.md).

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

- Every route except `/healthz` checks the bearer APP_TOKEN, before any of the body is
  read. The automatic documentation pages are off.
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
- On a stop signal, finish the current segment and put the note back. The attempt
  counts, as SPEC section 5 requires.
- A side thread writes `worker.heartbeat` every 10 seconds.

**1.5 Compose and Caddy**

- Services, networks and mounts as in SPEC section 2.3. The MCP server joins in Phase 2.
- Each container gets only its own env file.
- Caddy routes `api.<domain>` to the API and limits the upload size.
- Container logs rotate.

**1.6 Speed and accuracy test**

- Run it on the CAX11 itself, in its first hours. Hetzner bills by the hour, so if
  it is too slow, deleting the server costs a few cents.
- Use my own voice: clips of 3 seconds, 30 seconds, 5 minutes and 30 minutes,
  recorded in a quiet room and in the gym.
- Write down the transcription time divided by the audio length, the peak memory,
  and the mistakes in numbers and names.
- Choose small.en or base.en (SPEC 10.4) and record the numbers in this file. If even
  base.en is too slow, the next Hetzner size up is the fix.
- For scale: faster-whisper's own benchmark transcribes 13 minutes of audio in
  1 min 42 s with the small model, 8-bit, on 8 fast desktop threads. Two ARM cores
  will be several times slower, so a 30-minute note may take many minutes.

**1.7 First deploy**

- Server as in SPEC section 2.3: a CAX11 with Ubuntu 24.04 and my SSH key, behind a
  Hetzner Cloud Firewall that lets in only 22, 80 and 443.
- DNS: my DuckDNS name points at the server's IPv4 address, so `api.<name>.duckdns.org`
  and `mcp.<name>.duckdns.org` reach it.
- `deploy/server-setup.sh` installs Docker and the backup tools, prepares the user with
  uid 1000 and turns off password and root logins. Then check out the repository,
  build, start. `deploy/README.md` has every step.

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

**Goal:** Claude answers "What did I do today?" from my notes, and nobody else can.

The steps were checked on 2026-11-22 against the Claude connector documentation and
FastMCP 4.2.4.

**2.1 Prove the sign-in first**

This is the riskiest part of the project, so it comes before any real tool.

- Create a GitHub OAuth App. Its callback URL must be exactly
  `https://mcp.<domain>/auth/callback`.
- Build the smallest possible FastMCP server: one dummy read-only tool, FastMCP's
  `GitHubProvider`, and `base_url` set to `https://mcp.<domain>`. Use FastMCP 4.2.4
  or later, because that release fixes a security bug in the sign-in code.
- Caddy routes the whole host `mcp.<domain>` to port 8001, not only `/mcp`. The
  sign-in pages and the metadata documents live at other paths.
- In Claude, add a custom connector with the URL exactly `https://mcp.<domain>/mcp`
  and sign in. Expect FastMCP's consent page first, then GitHub.
- Call the dummy tool from Claude on the web, in the desktop app and on the phone.

**2.2 Lock it to my account**

- FastMCP has no allow-list, so by default any GitHub account can sign in. Add a
  check that runs on every request and refuses any token whose GitHub user ID is
  not ALLOWED_GITHUB_USER_ID.
- Let FastMCP cache the GitHub account check for a few minutes. By default it calls
  GitHub on every request.
- Leave MCP_STATIC_TOKEN unset. If I ever set it, write a small check for it:
  FastMCP's documentation says its built-in fixed-token check is not for production.

**2.3 Keep the sign-in across restarts**

- Give the MCP container its private volume (SPEC section 2.3) for FastMCP's
  sign-in store, plus a fixed signing key and a storage encryption key.
- Without these, Claude shows "Reconnect" after every restart of the container.

**2.4 Read-only access to the database**

- Mount `/data/db` read-only into the MCP container, and open SQLite in read-only mode.
- SQLite can read a WAL database on a read-only mount only while its `-wal` and
  `-shm` files exist. So the API and the worker each keep one connection open for
  as long as they run, and the MCP server starts after the API.
- If the database cannot be opened, the tool returns a clear "try again" error.
- If this proves unreliable in testing, stop and ask me. The fallback changes the spec.

**2.5 The three tools**

- `list_notes`, `search_notes` and `get_note` as in SPEC section 2.3, all marked read-only.
- They return only done notes that have text. Dates are `local_date`, and times are
  shown in each note's own time zone.
- Every response stays under 30,000 characters. Claude itself accepts about 150,000
  characters per result, and Claude Code 25,000 tokens, so the cap fits both.
- Search treats the query as plain words, so punctuation in it can never cause an error.
- The tool descriptions tell Claude what the diary is, how dates work, and to list
  the whole day for a question such as "What did I do today?".

**2.6 Connect everything**

- Claude on the web, desktop and phone all use the connector from step 2.1.
- Claude Code: `claude mcp add --transport http <name> https://mcp.<domain>/mcp`,
  then sign in with `/mcp`. If SPEC 10.3 settles on the fixed token instead, add
  `--header "Authorization: Bearer <token>"`.

**Built on 2026-11-22, checked on the laptop**

- `server/diary/mcp/`: the three tools, the one-account check on every request, the
  encrypted sign-in store on the `/state` volume, and strict Host checking.
- The MCP container mounts only `/data/db`, read-only. `deploy/check.sh` checks that
  it cannot write there, sees no audio and cannot reach the API.
- Step 2.4 held up: the MCP server reads a WAL database on a read-only mount while
  the API runs. With the API and the worker both stopped it cannot open the file, and
  the tools answer "try again in a minute"; after they start, reads work again.
- The GitHub scope asked for is `read:user`, enough to read the account ID. The sign-in
  may only return to Claude's callback or to localhost (Claude Code).
- Not done yet, because it needs the real server and a GitHub OAuth App: the sign-in
  from Claude (step 2.1) and connecting each Claude app (step 2.6).

**Done when**

- [ ] In Claude on the web and on the phone, "What did I do today?" returns the
      notes I uploaded in Phase 1.
- [ ] A second GitHub account can finish the sign-in, but every one of its requests
      is refused. A request with no token gets 401.
- [ ] After a restart of the MCP container, Claude still works without a new sign-in.
- [ ] Inside the MCP container, creating a file in `/data/db` fails, and
      `/data/audio` does not exist.
- [ ] Restarting the API and the worker does not leave the MCP server unable to read.
- [ ] A long note comes back in pages, and no response is over 30,000 characters.
- [ ] Notes recorded in two time zones on one calendar day both come back for that day.

## Phase 3: recording app

**Goal:** I record on the phone, and every clip reaches the server exactly once.

The steps were checked on 2026-11-22 against the Expo SDK 58 documentation.

**3.1 Backups first (server)**

- Create the B2 bucket: private, encryption on, "keep all versions". Until SPEC
  section 9 decides about keeping audio, add no rule that expires anything.
- Make a B2 application key for that bucket only that can list and add files but not
  delete them, and put it in `deploy/backup.env` on the server.
- A script makes a sqlite3 `.backup` copy of notes.db, uploads it, and syncs the
  audio folder. Cron runs it nightly and records whether it succeeded.
- Do one restore drill: rebuild a working data folder from the bucket alone.

**3.2 App skeleton**

- Decide first how the app gets onto my phone (see "Decisions I owe").
- A new Expo project on the current SDK (58 on 2026-11-22), strict TypeScript,
  development build.
- The four screens of SPEC section 2.2 as empty shells, with navigation.
- Settings keeps the server address and token in Secure Store, readable after the
  first unlock (`AFTER_FIRST_UNLOCK`). With the default setting, an upload that
  starts while the phone is locked could not read the token.
- A "test connection" button in Settings calls the API.

**3.3 Recording**

- expo-audio with the format in SPEC section 2.2. It can record straight into the
  documents directory, so the move in the spec has nothing left to do.
- Hold to record, release to stop, double-tap to lock. Drop clips under 500 ms. Stop
  at 30 minutes with the recorder's built-in limit.
- Read the duration before stopping. After the stop, iOS reports 0.
- Turn on background recording (the plugin option and the audio mode), so a locked
  or pocketed phone keeps recording.
- A phone call pauses the recorder without telling the app. Watch the recorder
  state, and when that happens, save what was recorded so far.
- Haptics on start, stop and lock. iOS may mute haptics while the microphone is on,
  so pair each one with a visible signal, and test on the phone.

**3.4 Queue**

- An expo-sqlite table with one row per clip: id (from expo-crypto), file, start
  time, time zone (from `Intl`), duration, state, attempts, next attempt time, last error.
- The row is written before anything else happens to the clip.
- At every launch, reconcile: a file without a row gets a row, and a row without a
  file is flagged.

**3.5 Uploader**

- expo-file-system's background upload, multipart, with the bearer token. Always
  name the file field explicitly. The call returns normally for error statuses too,
  so read the status code. For now the upload runs in the app's own session, because
  the background one crashes in expo-file-system 58.0.15 (SPEC 9, change 27).
- Handle the answer exactly as in SPEC section 2.2: confirm, park, or retry.
- One upload at a time, oldest first. Start the queue after each recording, when
  the app opens, and when the network returns.
- iOS runs no timers for a suspended app, so the retry delays apply while the app is
  open. An upload already handed to iOS can still finish in the background.
- If iOS ends the app in the middle of an upload, the clip is sent again at the
  next launch, and the server answers 200 if it already has it.
- Optional safety net: expo-background-task lets iOS wake the app now and then to
  continue the queue, at times iOS chooses. It is not in the spec's library list,
  so ask me before adding it.

**3.6 Field test**

- A day of real use that includes airplane mode, a locked phone, a phone call
  during a recording, and force-quitting the app during an upload.

**3.7 Quick trigger**

- First, a link that opens the app straight into recording. A shortcut in the iOS
  Shortcuts app can open that link from the Action Button, with no extra code in
  the app.
- Then check the Lock Screen. If iOS will not put that shortcut there, the app
  needs a control of its own: an App Intent that opens the app into recording.
  That takes `expo-app-intents` (new, marked alpha) or `@bacons/apple-targets`.
  Ask me before adding either.
- Measure the time from pressing to recording.
- Recording without opening the app is a much bigger step (SPEC 10.8). Do not
  start it without asking me.

**Built on 2026-11-22, checked without a phone**

- 3.1: `deploy/backup.sh`, `deploy/restore.sh` and `deploy/backup.env.example`.
  `deploy/tests/backup-test.sh` backs up and restores against a fake S3 folder, and a
  drill on the laptop's container data rebuilt it with every audio file matching.
  Creating the B2 bucket and its key, and the real drill, need the Backblaze account.
- 3.2 to 3.5 and 3.7 (the link): the app in `app/`. Typecheck, lint, 56 unit tests
  and an iOS bundle pass. The queue logic (order, park, retry, reconcile) is tested
  with an in-memory store. The queue row is written when recording starts, so even a
  recording cut off by the app stopping is kept.
- Not built: starting the queue when the network returns (needs `expo-network`, not in
  the spec's list), `expo-background-task` and the Lock Screen control (the plan says
  to ask first).
- Not checked: anything on a real iPhone. This Mac has no Xcode, so there was no
  simulator either. Steps 3.2 (how the app gets onto the phone) and 3.6 (field test)
  are mine to do.

**Done when**

- [ ] A restore drill has rebuilt the server's data from the bucket.
- [ ] 20 clips recorded in airplane mode all arrive in order after reconnecting,
      each exactly once, and each local file is deleted only after its confirmation.
- [ ] Force-quitting the app during an upload loses nothing and duplicates nothing.
- [ ] A clip that the server rejects is parked, and the next clip uploads.
- [ ] A 30-minute note recorded with the screen locked arrives complete.
- [ ] A phone call during a recording keeps everything said before the call.
- [ ] I have timed the quick trigger from a locked phone, and I accept the result.

## Phase 4: notes in the app

**Goal:** I can see, play, correct and delete my notes on the phone.

**4.1 Notes list**

- Notes grouped by `local_date`, newest day first, with each note's time and status.
- Clips still waiting on the phone appear in the list too, so today is complete
  even when I am offline.
- Pull to refresh, and load older days on scroll.

**4.2 Note detail**

- Play the audio from `GET /notes/{id}/audio`. expo-audio can send the bearer
  token with that request.
- Edit the text of a done note (`PATCH`). Delete a note in any state (`DELETE`),
  after a confirmation.

**4.3 Check against Claude**

- Compare the app's list for one day with Claude's answer for the same day.

**Built on 2026-11-22**

- 4.1 and 4.2 are in the app: the Notes list merges the server's notes with the clips
  still on the phone, by local date, and the detail screen plays, corrects and
  deletes. Step 4.3 needs the phone and Claude together.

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

**Built on 2026-11-22**

- 5.1: the retry button is on the note detail screen of a failed note (built with
  Phase 3).
- 5.2: `deploy/monitor.sh` has every check listed above and exits 1 with one line per
  problem. Tested against the laptop's containers: a stopped worker, a failed backup
  and an unreachable server are each reported. Since 2026-11-23 (SPEC 10.1),
  `.github/workflows/monitor.yml` runs it every two hours once `MONITOR_URL` is set.
- 5.3: not built. The plan says to ask first where the file lives and how I edit it.
- 5.4: `server/diary/core/ratelimit.py`, one bucket per client address (the last
  `X-Forwarded-For` entry, which Caddy sets), 120 requests a minute by default
  (`RATE_LIMIT_PER_MINUTE`), then 429 with `Retry-After`. On the API it runs before
  the token check, so token guesses are limited too; `/v1/healthz` is never limited.
  Through Caddy on the laptop, a burst of 125 got 123 answers and then 429.
  Since 2026-11-29 the MCP server also allows each address 10 client registrations an
  hour, and 50 an hour in all (each is a sign-in record that is kept), and FastMCP's
  hourly cleanup removes
  expired sign-in state from the `/state` volume (SPEC change 26).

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
| A read-only mount does not work with SQLite's WAL mode | Step 2.4 |
| iOS stops uploads when the app is in the background | Step 3.5 |
| The lock-screen trigger cannot be built in Expo | Step 3.7 |

## Configuration and secrets

Each container receives only its own rows. The first three names come from the spec;
the others are suggestions.

| Name | Given to | What it is |
|---|---|---|
| `APP_TOKEN` | API | The bearer token the app sends |
| `ALLOWED_GITHUB_USER_ID` | MCP server | My numeric GitHub user ID |
| `MCP_STATIC_TOKEN` | MCP server | Optional fixed token. Unset by default |
| `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET` | MCP server | The GitHub OAuth App |
| `MCP_BASE_URL` | MCP server | `https://mcp.<domain>` |
| `JWT_SIGNING_KEY` | MCP server | Signs the tokens the MCP server issues |
| `STORAGE_ENCRYPTION_KEY` | MCP server | Encrypts the sign-in store |
| `WHISPER_MODEL` | Worker | small.en or base.en |
| `DOMAIN` | Caddy | `<domain>`, which is `<name>.duckdns.org` |
| `BACKUP_BUCKET`, `BACKUP_ENDPOINT_URL` | Backup job | The B2 bucket and its S3 endpoint |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | Backup job | The B2 key that can list and add files only |
| `MONITOR_URL` | GitHub Actions variable | `https://api.<domain>/v1`, for the monitoring job |

The backup job reads `deploy/backup.env` on the server. No container sees it.
