# Voice diary: specification

**Status:** design agreed on 2026-11-22. No code is written yet.

This file is the source of truth. `docs/architecture.md` draws this design and
`docs/implementation-plan.md` schedules it. If either one disagrees with this file,
this file wins.

Rules for anyone, person or AI, who works from this spec:

- If something is ambiguous or contradicts this file, stop and ask me.
- Do not resolve the open questions in section 9 yourself.
- Do not add components, ports or flows that are not described here.
- `<domain>` is a placeholder until the domain name is chosen.

## 1. What I'm building

A voice diary of my day. When something happens, I hold a button, say it in a few
seconds, and release:

- "I'm at the gym."
- "Bench 45 kg for 3 reps."
- "Called mom."
- "Thinking of getting a tattoo."
- "Need to buy groceries tomorrow."

Every note is saved with its time, turned into text, and kept on my own server.
Later I look back in two ways:

- **In the app:** today's notes in time order. I can play, correct or delete them.
- **By asking Claude:** "What did I do today?", "What do I still have to do?",
  "How has my bench press changed this month?", "When did I last call mom?"

What matters most, in this order:

1. **Recording is instant.** Most notes are a few seconds long and there are many
   a day. If recording takes more than a moment, I will stop doing it.
2. **No note is lost.** A note stays on the phone until the server confirms it has it.
3. **Every note is a moment in time.** A note belongs to the local day and time
   where I recorded it.
4. **It is private.** Only I can sign in. Claude can read my notes but can never
   change or delete them.

To-dos are not stored as tasks. Claude works them out by reading the notes: "need to
call mom" in the morning and "called mom" later means it is done.

It is single-user (just me) for now and may become a product later.

## 2. Components

### 2.1 Recorder (push to talk)

- Hold to record, release to stop. Double-tap locks recording for long notes.
- A quick trigger from the lock screen opens the app straight into recording.
- For now the iPhone itself is the recorder. A dedicated Bluetooth device is future work.

### 2.2 iOS app

- Expo (React Native), strict TypeScript, development build.
- Libraries: expo-audio (record and play), expo-sqlite (upload queue),
  expo-secure-store (server address and token), expo-haptics,
  expo-file-system (move the clip, background upload), expo-crypto (note ids).
- Records AAC in .m4a, mono, 16 kHz, 32 kbps. Minimum clip 500 ms, maximum 30 minutes.
- On stop: moves the file to the documents directory, inserts a queue row
  (UUID v4 id, start time, IANA time zone, duration), then uploads.
- Upload queue: one clip at a time, oldest first, background transfer. For now the
  transfer runs in the app's own session instead (section 9, change 27).
  - **201 or 200:** the server has the clip. Only now is the local file deleted.
  - **400, 409, 413, 415 or 422:** the server will never accept this clip as it is.
    The app parks it: it keeps the file, marks the clip rejected, shows it to me, and
    moves on to the next clip. I can retry or discard a parked clip.
  - **Anything else** (no connection, timeout, 5xx, 429, 401, 403, 404): retry with a
    delay doubling from 5 seconds to 5 minutes, and never give up. If the cause looks
    like wrong settings (401, 403, 404), the app also shows a warning.
  - iOS runs no timers for an app it has suspended. The delays apply while the app
    is open, and the queue carries on the next time the app runs.
- Screens: Record, Settings, Notes (list by day), Note detail (play, edit, delete).
- Edits and deletes happen only in the app.

### 2.3 Server

One Hetzner Cloud CAX11 (2 ARM cores, 4 GB, 40 GB disk), Ubuntu 24.04, Docker Compose.
Hetzner does not encrypt the disk at rest; the backups in B2 are encrypted (2.5).
A Hetzner Cloud Firewall in front of it lets in only 22, 80 and 443.
Four containers plus one shared data volume:

- **Caddy:** the only container with public ports (80, 443). Handles HTTPS
  certificates. Routes `api.<domain>` to the App API and `mcp.<domain>` to the MCP server.
- **App API:** Python 3.12, FastAPI, internal port 8000. Base URL
  `https://api.<domain>/v1`. Endpoints: `GET /healthz`, `POST /notes`,
  `GET /notes/{id}`, `GET /notes`, `GET /notes/{id}/audio`, `PATCH /notes/{id}`,
  `DELETE /notes/{id}`, `POST /notes/{id}/retry`. Applies database migrations at start.
- **Transcription worker:** faster-whisper, model small.en, 8-bit on CPU (fallback
  base.en). One job at a time. Its voice filter is on, so silence is skipped.
  No network at all: the container joins no Docker network, and the model is built
  into its image.
- **MCP server:** FastMCP for Python, HTTP transport at `/mcp`, internal port 8001.
  Public URL `https://mcp.<domain>/mcp`. Three read-only tools:
  `list_notes(start_date, end_date, cursor)`,
  `search_notes(query, start_date, end_date, limit)`, `get_note(id, cursor)`.
  Opens the database in read-only mode. Returns only finished notes. Dates and times
  are local to the place where each note was recorded. Responses are capped at
  30,000 characters and paged with a cursor; the cursor on `get_note` pages through
  one long note.
- **Data volume** at `/data`:
  - `db/notes.db` (SQLite, WAL mode)
  - `audio/YYYY/MM/<id>.m4a`
  - `worker.heartbeat`

  The API and the worker mount all of `/data`. The MCP server mounts only `/data/db`,
  read-only, so it cannot see the audio and cannot change any data.
- **Docker networks:** two internal networks. Internal means that neither has public
  ports: only Caddy publishes 80 and 443. One joins Caddy and the API, and has no way
  out to the internet. The other joins Caddy and the MCP server. The API and the MCP
  server cannot reach each other. The worker joins neither. The MCP server's network
  allows the outbound connections listed in section 6 (see section 10.10).
- **Nightly backup job:** a cron job on the server itself, not a container (section 4.5).
- **Private storage:** Caddy keeps its certificates, and the MCP server keeps its
  sign-in state, each in a small volume of its own. No other container mounts either.
  The sign-in state is the tokens the MCP server has issued, plus GitHub's token in
  encrypted form.

### 2.4 Claude

- Uses the MCP server as a custom connector added by URL.
- Claude on web, desktop and mobile reaches the MCP server from Anthropic's cloud,
  not from my device. Claude Code on my laptop connects to it directly.

### 2.5 External services

- **GitHub:** identity provider for the connector's OAuth sign-in.
- **Backblaze B2 bucket:** private, encrypted by B2, keeps every version of every file.
  Receives nightly backups through B2's S3-compatible API.
- **DuckDNS:** a free name, `<name>.duckdns.org`, that points at the server. So
  `<domain>` is `<name>.duckdns.org`, and the hosts are `api.<name>.duckdns.org` and
  `mcp.<name>.duckdns.org`.
- **GitHub Actions:** a scheduled job checks `/healthz` from outside and emails me
  when something is wrong (10.1).

## 3. Data model (summary)

- Table `notes`: id, recorded_at (UTC), timezone, local_date, duration_ms, audio_path,
  audio_bytes, audio_sha256, status, transcript_original, transcript_edited, model,
  attempts, last_error, claimed_at, created_at, updated_at.
- `local_date` is the calendar date at the place of recording. It is worked out from
  recorded_at and timezone when the note is stored. The app's day list and Claude's
  date filters both use it.
- Table `notes_fts`: SQLite FTS5 full-text index, one row per note. It matches word
  forms, so "bench" also finds "benched" and "benching".
- Effective text = the edited transcript if one exists, otherwise the original.
  The app, the search index and Claude all use the effective text.

## 4. Data flows

### 4.1 Write path

1. I record a clip. The app saves it locally and queues it.
2. The app sends `POST /v1/notes` (multipart) over HTTPS with the bearer APP_TOKEN.
3. The API hashes the file, checks it decodes as audio, stores it under `/data/audio`,
   and inserts a note with status pending.
   201 = stored. 200 = same id and same bytes already stored. 409 = same id, different bytes.
4. The worker claims the oldest pending note atomically, sets transcribing, and adds
   one to attempts.
5. On success it saves the transcript, sets done, and updates the search index in one
   transaction. The save applies only if the note still exists and is still
   transcribing, so a note I deleted in the meantime stays deleted.

### 4.2 Read path

1. I ask Claude a question about my notes.
2. Claude calls a tool on `https://mcp.<domain>/mcp` over HTTPS with an OAuth bearer token.
3. The MCP server reads from notes.db (read-only) and returns note text.
4. Claude answers from that text.

### 4.3 Edit path

- The app sends `PATCH /v1/notes/{id}`. The API sets transcript_edited and updates the
  search index. Claude then sees the corrected text.
- `DELETE` removes the row, the search entry and the audio file.

### 4.4 Connector sign-in (first use)

Checked on 2026-11-22 against the Claude connector documentation, FastMCP 4.2.4 and
the MCP specification.

1. Claude calls `https://mcp.<domain>/mcp` with no token and gets 401 with a
   WWW-Authenticate header pointing at the OAuth metadata.
2. Claude reads the metadata from `mcp.<domain>`: the protected-resource document,
   then the authorization-server document.
3. Claude opens the MCP server's `/authorize` page in my browser, with PKCE (S256).
   Claude identifies itself with its published client ID, which is a URL on
   claude.ai. The MCP server fetches that URL to check who is asking.
4. The MCP server shows me a consent page that names Claude. I approve.
5. The MCP server sends my browser to GitHub, where I sign in.
6. GitHub returns to `https://mcp.<domain>/auth/callback`. The MCP server exchanges
   GitHub's code for a GitHub token and stores it encrypted. That token never
   leaves the server.
7. The MCP server returns my browser to `https://claude.ai/api/mcp/auth_callback`
   with a code of its own.
8. Claude exchanges that code at the MCP server's `/token` for a token signed by
   the MCP server.
9. On every request, the MCP server checks its token, confirms the GitHub account
   behind it, and rejects the request unless that account's user ID is
   ALLOWED_GITHUB_USER_ID.

FastMCP has no allow-list of its own: any GitHub account can get through steps 1 to
8. Step 9 is what keeps everyone else out.

Claude Code signs in the same way, except that step 7 returns to a local address on
my laptop.

### 4.5 Backup flow

- Nightly, a cron job on the server makes a sqlite3 `.backup` copy of notes.db and
  syncs that copy and the audio folder to the B2 bucket.
- It signs in with a B2 application key limited to that bucket, which can list and add
  files but not delete them. The key is in `deploy/backup.env` on the server, readable
  only by the owner of the data folder. No container sees it.

## 5. Note lifecycle

- pending -> transcribing -> done
- The worker adds one to attempts when it claims a note.
- An error returns the note to pending. If that was its third attempt, it becomes
  failed instead.
- When the worker starts, any note still in transcribing was abandoned by a crash.
  It is treated like an error: back to pending, or failed on the third attempt.
- failed -> pending through `POST /notes/{id}/retry`, which sets attempts back to 0.
- Edits are allowed only on done notes. Deletes are allowed in any state.

## 6. Trust boundaries and credentials

- **App to API:** HTTPS, one long random bearer token (APP_TOKEN).
- **Claude to MCP server:** HTTPS, OAuth through GitHub limited to my one account.
  The account is checked by its numeric user ID (ALLOWED_GITHUB_USER_ID) on every
  request. The token Claude holds is issued and signed by the MCP server, with a key
  that only the MCP container has. An optional fixed token (MCP_STATIC_TOKEN) is also
  accepted, but only if I set it. It is off by default.
- **MCP server to GitHub:** HTTPS. During sign-in it uses the GitHub OAuth app's
  client ID and secret. Afterwards it uses the stored GitHub token to confirm the
  account behind a request.
- **MCP server to claude.ai:** HTTPS with no credential, during sign-in only, to
  read Claude's published client details. This and GitHub are the MCP server's only
  outbound connections. A client ID that is a URL anywhere other than claude.ai or
  claude.com is refused before anything is fetched.
- **Backup job to B2:** HTTPS with the bucket's list-and-write application key.
- **Me to the server:** SSH with my key, as the user with uid 1000. Password and
  root logins are off (10.2).
- **Monitoring to the API:** the public `/healthz` only, from GitHub Actions. It
  returns no note data.
- The app's credential and Claude's credential are separate. Leaking one must not
  expose the other. Each container is given only its own secrets.
- Caddy is the only container with public ports. The API and the MCP server each
  listen only on their own internal Docker network. The worker has no network.
- The write path and the read path meet only at the data volume. Both enter through
  Caddy, which only routes by host name.
- Audio never travels on the read path: the MCP server cannot see the audio folder.
  Claude never touches the write path. The MCP server cannot write to the data
  volume: its mount is read-only.

## 7. Volume and cost

- I expect over 30 minutes of audio a day. Plan for 60. Audio is about 0.25 MB a minute.
- Running cost is about €6.50 a month: the CAX11 with its public IPv4 address
  (Hetzner prices as of November 2026). DuckDNS, GitHub sign-in, GitHub Actions and
  B2's first 10 GB are free. 60 minutes a day is about 5 GB a year, so B2 stays free
  for about two years and then costs cents a month.

## 8. Build phases

1. Server core: API upload, worker, database.
2. Claude connection: MCP server, OAuth, connector.
3. Recording app: record, queue, upload. Nightly backups must be running before I
   rely on the app, because from here on the phone deletes its own copies. The quick
   trigger from the lock screen comes right after recording works.
4. Notes in the app: list, play, edit, delete.
5. Daily-use polish: retry, monitoring email alerts, vocabulary file, rate limits.
6. Later: Bluetooth recorder device, more languages, Claude write tools, daily digests,
   vector search, Android, multi-user product, a chat box in the app with an agent
   behind it. The agent would call the Claude API and use the same three read-only tools.

## 9. Open questions (do not resolve these yourself)

Decided on 2026-11-23, when I asked for the lowest cost:

- **Connector sign-in provider:** GitHub.
- **Domain name:** a free DuckDNS name, `<name>.duckdns.org` (2.5). A bought domain
  can replace it later by changing `DOMAIN`, DNS and the GitHub OAuth App.
- **AWS versus a cheaper VPS:** a Hetzner CAX11 VPS (2.3). Without an instance role, the
  backup job uses a stored B2 key that can only list and add files (4.5).

Still open:

- **Whether audio is kept forever.** Two facts bear on it:
  - 60 minutes a day is about 5 GB a year, so the 40 GB disk lasts roughly 6 years.
  - A versioned bucket keeps deleted audio and old database copies until a rule
    expires them. Deleting a note in the app does not remove it from the backups.

## 10. Not settled yet

These are gaps, not decisions. Each needs an answer before the phase that uses it.

1. **What sends the monitoring emails** (Phase 5). Decided 2026-11-23: a scheduled
   GitHub Actions job runs `deploy/monitor.sh` against `/healthz`, and GitHub emails me
   when it fails. `/healthz` reports the backup and the disk too, so one outside check
   covers every alert.
2. **How I log in to the server to manage it.** Decided 2026-11-23: SSH with my key
   only, as the user with uid 1000 (section 6).
3. **Which credential Claude Code uses:** OAuth, or MCP_STATIC_TOKEN. The design
   allows both. Three facts: Claude Code can do the OAuth sign-in by itself. The
   hosted Claude apps cannot send a fixed token for me (that option is a limited
   beta), so MCP_STATIC_TOKEN would serve only Claude Code and scripts. And FastMCP's
   documentation says its built-in fixed-token check should not be used in production.
4. **When the base.en fallback is used.** Assumed: I switch to it by hand if small.en
   is too slow on the server. The speed test in Phase 1 decides.
5. **What "retry" in Phase 5 covers.** Assumed: the retry button for failed notes in the app.
6. **Claude write tools (Phase 6)** would break the rule that the MCP server cannot
   write. That is a redesign, not one more tool.
7. **Where Caddy's certificates come from.** Caddy gets them by itself (from Let's
   Encrypt by default). The design does not describe that connection.
8. **Recording without opening the app.** The quick trigger in section 2.1 opens the
   app. Starting a recording behind the lock screen needs a Live Activity and
   recording code written in Swift, because Expo cannot yet run the app's own code
   there. Phase 3 measures whether the simple trigger is fast enough.
9. **Costs outside the €6.50 a month:** none for now. Decided 2026-11-23: no Apple
   Developer Program; the app is installed from Xcode with a free Apple ID and has to be
   reinstalled every 7 days. The $99-a-year membership removes that, if it gets tiresome.
10. **How the MCP server's outbound limit is enforced** (before the MCP server joins in
    Phase 2). Section 6 allows it to reach only GitHub and claude.ai. A Docker network
    reaches either the whole internet or nothing, so the network alone cannot keep
    that limit. It needs something more, such as an outbound proxy or firewall rules
    on the server. Until then the Claude-side network has full internet. In Phase 1
    only Caddy is on it, which needs the internet for its public ports and its
    certificates (10.7).

## 11. Changes from the original brief

All agreed on 2026-11-22. "Was" quotes or summarises the brief.

**Use case**

1. Section 1 is rewritten around a diary of my day. *Was:* "I hold a button, speak a
   short note, and release. Later I ask Claude to summarize my notes or answer
   questions about them."

**Reliability**

2. Clips the server permanently rejects are parked, so they no longer block the
   queue. *Was:* every failure was retried forever, one clip at a time.
3. The worker resets every note still in transcribing when it starts. *Was:* only
   notes "stuck in transcribing for over 15 minutes". With one worker, any such note
   is abandoned, however recent.
4. An attempt is counted when the worker claims a note, so crashes count too.
   *Was:* "An error returns the note to pending and adds one to attempts."
5. Retry sets attempts back to 0. *Was:* not stated.
6. The worker's final save applies only if the note is still transcribing.
   *Was:* not stated; a note deleted mid-transcription could leave a search entry behind.
7. `get_note` takes a cursor. *Was:* `get_note(id)`. A 30-minute note can reach the
   30,000-character cap by itself.

**Security**

8. The allowed GitHub account is identified by numeric user ID. *Was:*
   ALLOWED_GITHUB_LOGIN (a username, which can be renamed and then taken by someone else).
9. MCP_STATIC_TOKEN is off unless set. *Was:* "optional"; now stated outright.
10. The MCP server mounts only `/data/db`, read-only, and notes.db moved to
    `/data/db/notes.db`. *Was:* the whole of `/data` mounted in all three Python
    containers, with notes.db at `/data/notes.db`.

**Diary behaviour**

11. Dates and times are local to where each note was recorded, and `local_date` is
    added to the notes table. *Was:* "times in my home time zone".
12. Search matches word forms. *Was:* not stated.
13. The worker's voice filter is on. *Was:* not stated.
14. The quick trigger from the lock screen moved from Phase 5 to Phase 3.

**Backups**

15. Backups are run by a cron job on the server with the EC2 instance role.
    *Was:* not stated who runs them or with which credential.
16. Backups moved from Phase 5 to Phase 3.

**Networks**

17. Two internal Docker networks instead of one, and the worker on none.
    *Was:* one internal network, with the worker described both as on it and as
    having "no network exposure at all".

**Needed to make the brief work**

18. expo-file-system and expo-crypto are added to the library list. The brief
    describes moving files, background upload and UUIDs, which need them.
19. The MCP server's connections to GitHub and to claude.ai, and its GitHub client
    ID and secret, are written down in section 6. The OAuth sign-in in the brief
    already implies them.
20. The sign-in steps in section 4.4 are corrected against the current
    documentation. They now include the two metadata documents, Claude's published
    client ID, the consent page, and a token issued by the MCP server instead of
    GitHub's own. *Was:* six steps without these.
21. Caddy and the MCP server each get a small private volume. Without one, Caddy
    would request new certificates, and Claude would have to reconnect, after every
    restart.
22. Two limits of iOS are written into section 2. The upload retry delays run only
    while the app is open, and the quick trigger opens the app instead of recording
    behind the lock screen.
23. A chat box in the app, with an agent behind it, is added to the Phase 6 list.
24. Section 2.3 now says what "internal" means for the networks, and section 10.10
    records that Docker alone cannot limit the MCP server to GitHub and claude.ai.
    Found while building the containers in step 1.5.
25. Decided on 2026-11-23, for the lowest cost: a Hetzner CAX11 instead of EC2, a free
    DuckDNS name instead of a bought domain, a Backblaze B2 bucket with a list-and-write
    key instead of S3 with the instance role, GitHub sign-in, SSH with a key only,
    alert emails from a scheduled GitHub Actions job, and a free Apple ID. `/healthz`
    also reports the last backup and the disk use. *Was:* EC2 t4g.medium with an
    encrypted disk, S3 with the instance role, about $33 a month, and these questions
    open. The disk is no longer encrypted at rest.
26. Found in a security review on 2026-11-29 and fixed: the MCP server refuses client
    ID URLs outside claude.ai and claude.com before fetching them (section 6), allows
    each address 10 client registrations an hour and everyone together 50 (each is a
    record that is kept), and removes expired sign-in state, so strangers cannot fill
    its disk. `/healthz` counts a disk as full when it runs
    out of space or of files. The nightly backup reads `DATA_DIR` from `deploy/.env`,
    as Compose does, so it follows a restored data folder.
27. Decided on 2026-11-29, for now: uploads run in the app's own session instead of
    iOS's background transfer. expo-file-system 58.0.15, the newest, crashes the app
    on the first background-session upload (expo/expo#54360 and #54432), which the
    first install on the iPhone hit. An upload cut off when the app leaves the
    screen is sent again the next time it opens, and the server answers 200. Go back
    to the background transfer once Expo ships a fix and an upload on the iPhone no
    longer crashes. *Was:* background transfer.
