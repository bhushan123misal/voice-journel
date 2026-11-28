> **Proposal for my decision, not approved.** Written on 2026-11-29. Where it differs from
> `docs/SPEC.md`, the spec wins until I approve a change.

# Pending approvals: decision memos

Written 2026-11-29. Nothing in the repository was changed. Library facts were checked
on the web that day. Each memo lists its sources, and says what could not be confirmed.

Why these need you. CLAUDE.md says no library outside SPEC 2.2 is added without your
approval (items 1, 2, 3, 5). The spec says no component or flow is added that it does
not describe (items 4, 6). Item 7 is an open question in SPEC 9, so it gets options
only.

| # | Item | Recommendation |
|---|---|---|
| 1 | expo-network | Approve |
| 2 | expo-background-task | Defer until the field test (3.6) |
| 3 | Lock Screen / Control Center control | No new code yet: use the existing link with a shortcut, and time it |
| 4 | Vocabulary file | A file in the data folder, passed as `hotwords` |
| 5 | expo-asset and expo-dev-client in SPEC 2.2 | Approve both |
| 6 | MCP outbound limit | A small outbound proxy with a host allow-list |
| 7 | Audio retention | **Owner decides.** Options and costs only |

---

## 1. expo-network: restart the queue when the network returns

**What it is.** An official Expo module that reports changes in the phone's
connection. `addNetworkStateListener` calls back with `isConnected` and `type`. It has
no config plugin and needs no iOS permission. The SDK 58 version is 58.0.6, with no
dependencies.

**Why it matters day to day.** Today the queue runs after each recording, at launch,
and when the app comes to the front. A failed upload waits out its retry delay, which
doubles up to 5 minutes. With the listener, the waiting clip goes as soon as the phone
is back online, for example when you walk out of a basement gym with the app open. It
only helps while the app is running (open, or recording with the screen locked),
because iOS sends no events to a suspended app. At best, clips arrive up to 5 minutes
sooner. It does not affect whether clips are lost: the file stays on the phone either
way.

**Options.**

- **A. Approve.** Costs nothing. It is a small official module that updates with the
  SDK. Risk is low. On iOS, `isInternetReachable` "will always be the same as
  `isConnected`". So Wi-Fi with a sign-in page triggers one failed try, and the clip
  goes back to the normal delay. That is harmless.
- **B. Do nothing.** While the app is open, the queue still recovers within 5 minutes.
  It also tries again at once when the app comes to the front.

**What changes if approved.**

- `npx expo install expo-network` (package.json and package-lock.json).
- `app/src/DiaryContext.tsx`: about 12 lines next to the AppState listener (lines
  88–93). They call `queue.wakeUp()` only when the phone goes from offline to online.
- A small pure helper with a test, about 20 lines. Jest may need a mock.
- Docs:
  - SPEC 2.2 library list: one line, plus a change entry in SPEC 11.
  - app/README: remove the "Not built" bullet.
  - Plan 3.5: update the "Not built" note. Step 3.5 already says "when the network
    returns", so only the library list is new.

**Recommendation: approve.** It is small, official and needs no configuration. It
finishes something step 3.5 already asks for.

Sources: https://docs.expo.dev/versions/latest/sdk/network/ (v58.0.0 reference);
https://registry.npmjs.org/expo-network (58.0.6).

---

## 2. expo-background-task: periodic background upload attempts

**What it is.** An official Expo module. On iOS it uses BGTaskScheduler: iOS wakes the
app at times it chooses and runs a JavaScript task.

- The minimum interval is 15 minutes, and the default is 12 hours.
- iOS runs the task only when the battery has enough charge (or the phone is charging)
  and the network is available. It often runs in windows such as overnight.
- It does not run after you swipe the app away.
- It needs `expo-task-manager`, which it installs as a dependency. So two native
  modules outside SPEC 2.2 come in.
- Prebuild adds the `processing` background mode and the identifier
  `com.expo.modules.backgroundtask.processing` to Info.plist.
- It does not work on the iOS simulator, and its test trigger works only in debug
  builds.

**Why it matters day to day.** It closes one gap. Say an upload fails for lack of
signal and then iOS suspends the app. Today that clip waits until the app runs again.
Uploads already handed to iOS carry on in the background anyway (expo-file-system's
background session). The app also opens for every recording, and each recording runs
the queue. So the gap is mostly the last clips before a long break, for example the
evening's last clip, followed by asking Claude on the laptop "What did I do today?".
A background task would narrow that gap, but iOS decides when it runs, and that may be
hours later.

**Options.**

- **A. Approve now.** Costs nothing in money. Risk is medium:
  - The task runs JavaScript with no screen mounted. So it must open the queue's
    database and the settings itself. The token is already readable after the first
    unlock (step 3.2).
  - It must share one queue with the app. Otherwise two queues could send the same
    clip at once. The server would answer 200, so nothing is duplicated, but it wastes
    uploads and can confuse the row's state.
  - iOS can stop the task at any moment. The queue already copes with that.
  - It is hard to test: there is no simulator, the test trigger works only in debug
    builds, and the real timing is unpredictable.
- **B. Defer** until the field test (step 3.6) shows clips waiting for hours. Costs
  nothing.
- **C. Reject.**

**What changes if approved.**

- `npx expo install expo-background-task`, which brings expo-task-manager.
- New `app/src/queue/background.ts`, about 60–80 lines. It calls
  `TaskManager.defineTask` at module scope and is imported from `app/index.ts`. It
  opens the store and the settings, then runs the shared queue until the queue is
  empty or iOS stops it.
- `app/src/DiaryContext.tsx`: use the same queue instance and register the task,
  about 20–30 lines changed.
- Tests with the in-memory store, about 50 lines.
- Docs:
  - SPEC 2.2: add two libraries. The bullet "iOS runs no timers…" gains "or when iOS
    wakes it for a background task".
  - Plan 3.5 and app/README.

**Recommendation: defer (B).** The gain is uncertain and iOS controls it. The code
touches the queue, which "no note is lost" depends on. Decide again with field-test
numbers.

Sources: https://docs.expo.dev/versions/latest/sdk/background-task/ ;
https://docs.expo.dev/versions/latest/sdk/task-manager/ ;
https://registry.npmjs.org/expo-background-task (58.0.13, depends on
expo-task-manager ~58.0.14).

Not confirmed:
- Whether Expo submits a processing task or an app-refresh task. The docs name only
  the `processing` identifier.
- Whether a free Apple ID affects it. UIBackgroundModes is an Info.plist setting, the
  same kind as the `audio` mode the app already uses, so I expect not.

---

## 3. A Lock Screen / Control Center control that opens the app into recording

**What it is.** SPEC 2.1 says a quick trigger from the lock screen opens the app
straight into recording. That part is built: `voicediary://record` opens the app and
starts a hands-free recording (`isRecordLink` in `app/src/App.tsx`). app/README
describes a one-action shortcut ("Open URLs") on the Action button. The question is
whether that is enough, or whether the app needs a control of its own.

**Why it matters day to day.** "Recording is instant" is priority 1. Plan 3.7 asks for
the time from pressing to recording to be measured and accepted.

**Options.**

- **A. No new code: one shortcut, placed where iOS allows it.**
  - **Action button**, if the phone has one.
  - **Back Tap**: Settings, Accessibility, Touch, Back Tap. A double or triple tap
    runs a shortcut (iPhone 8 and later, iOS 14 and later).
  - **Control Center**: since iOS 18, a Shortcuts control "can be configured to run
    any available shortcut or open apps" (Apple).
  - **Lock Screen** (the two controls at the bottom): third-party guides say you can
    choose a shortcut you made. Apple's own page names only App Shortcuts there (iOS
    18.2). Not confirmed; two minutes on the phone will settle it.

  Costs nothing. Risk: Shortcuts adds a step. It may show a banner, or ask once before
  it opens the app. Measure it.
- **B. An App Shortcut with `expo-app-intents`.** This is official Expo, for SDK 58,
  version 0.5.19. Its docs say: "This library is currently in alpha and will
  frequently experience breaking changes."
  - The intent is written in Swift (`openAppWhenRun = true`). It hands the call to
    JavaScript through `useAppIntents()`.
  - You get "Start recording" as a real action in Shortcuts, Siri and Spotlight.
  - Since iOS 18.2, App Shortcuts can be added as controls in Control Center and on
    the Lock Screen (Apple). No widget extension is needed.
  - Costs nothing in money. It also brings in `@expo/ui`.
  - Risks: it is alpha, and may break at SDK updates; there is Swift to maintain; and
    the docs do not say whether a free Apple ID can sign it. The intent sits in the
    main app with no extension, so I expect it can. Not confirmed.
- **C. A control widget with `@bacons/apple-targets`.** A community plugin by Evan
  Bacon. Its `widget` targets support ControlWidget, shown "in the control center,
  Siri suggestions, the lock screen, and Shortcuts". It needs iOS 18, and adds a
  widget extension written in Swift.
  - Risk: its newest release, 5.0.0 (2026-07-17), depends on `@expo/prebuild-config`
    ~55.0.6. Support for SDK 58 is not confirmed.
  - The author writes: "I haven't tested all of these and they may not work."
  - The extension must be signed too, and that is not confirmed with a free Apple ID.
  - This option needs the most code.
- **Not a fit:**
  - `expo-widgets` (official, SDK 58) documents Home Screen widgets and Live
    Activities, not controls, and needs an App Group.
  - Recording without opening the app is SPEC 10.8, out of scope.

For every option, I could not confirm in Apple's docs whether iOS asks for Face ID
before an app opens from a locked phone. Expect that it does.

**What changes if approved.**

- **A:** app/README "Quick trigger", about 8 more lines for Control Center, Lock
  Screen and Back Tap. No code and no spec change.
- **B:**
  - `npx expo install expo-app-intents`, then `npx expo-app-intents init`.
  - app.json: the plugin, and `experiments.inlineModules.watchedDirectories`.
  - `app/app-intents/StartRecording.swift`, about 30–50 lines.
  - `app/src/App.tsx`, about 10–15 lines that send the intent down the link's start
    path.
  - Docs: SPEC 2.2 (two libraries), plan 3.7, app/README.
- **C:**
  - `app/targets/<control>/`: Swift (about 80–120 lines) and `expo-target.config.js`.
  - app.json: the plugin.
  - Docs: SPEC 2.2, plan 3.7, app/README.

**Recommendation: A now, and time it from a locked phone (plan 3.7).** Approve no
library yet. If iOS will not put the shortcut on the Lock Screen, or it is too slow,
choose B over C: it is official, and needs no extension and no App Group.

Sources: https://support.apple.com/121131 (What's new in Shortcuts, iOS 18 and 18.2);
https://support.apple.com/111772 (Back Tap);
https://docs.expo.dev/versions/latest/sdk/app-intents/ ;
https://github.com/EvanBacon/expo-apple-targets ;
https://registry.npmjs.org/@bacons%2Fapple-targets ;
https://docs.expo.dev/versions/latest/sdk/widgets/ ; third-party, not Apple:
https://maketecheasier.com/change-lock-screen-shortcuts-iphone/ .

---

## 4. The vocabulary file (plan step 5.3)

**What it is.** A list of names and terms (exercises, people, places) that the worker
gives Whisper as a hint. The plan's Done-when: a name Whisper got wrong comes out right
after it is added. The spec does not say where the file lives or how you edit it.

**How faster-whisper uses a hint.** I checked the locked version, 1.2.1, in
`server/.venv` and on GitHub.

- `initial_prompt` is text for "the first window". The worker runs with
  `condition_on_previous_text=False` (`server/diary/worker/transcriber.py`, line 78),
  so this prompt reaches only the first 30 seconds. That is fine for short notes, but
  the rest of a long note gets no hint.
- `hotwords`: "Hotwords/hint phrases to provide the model with. Has no effect if
  prefix is not None." It is added to the prompt of every 30-second window. The worker
  uses no prefix.
- Both are cut to 223 tokens (`max_length // 2 - 1`). For hotwords, the first 223
  tokens are kept, so put the most important names first. That allows a few dozen to
  about a hundred names, because rare names take several tokens.
- They are hints, not rules: Whisper may still spell a name its own way.
- A risk to test: on clips that are almost silent, Whisper may write hint words that
  were never said. The voice filter makes this less likely. The docs do not cover it;
  the slow test can.
- A longer prompt adds some work to each window. Not measured yet; the speed test
  (step 1.6) can check it.

**Where it could live, and how you edit it.**

- **A. A file in the data folder**, `/data/vocabulary.txt`: one name or term per line,
  with `#` for comments.
  - You edit it over SSH, with `nano`.
  - The worker reads it again when the file changes, so the next note uses it, with
    no restart.
  - It is not in git, so names of people stay out of the repository.
  - The MCP server cannot see it, because it mounts only `/data/db`.
  - It must be added to the nightly backup, which today copies only the database and
    the audio.
- **B. A file in the repository, built into the worker image.** It is versioned in
  git. But every edit means commit, pull on the server, and rebuild the image. It also
  puts names of people in the repository.
- **C. A value in `worker.env`** (`WHISPER_HOTWORDS=…`). This is the least code. But
  it is one long line that is awkward to edit, the worker needs a restart after each
  change, and env files are never backed up.
- **D. Edit it in the app (Settings), and store it in notes.db.** This is the most
  convenient: you fix the list on the phone, right after a wrong transcript, and it is
  backed up with the database. But it adds an API route and a table that SPEC 2.3 does
  not describe, so the spec changes. About 200 lines across the server, the app and
  the tests.

**What changes if A is approved.**

- `server/diary/core/settings.py`: one path property, about 3 lines.
- `server/diary/worker/transcriber.py`: read, clean and cache the list, and pass
  `hotwords=`. About 25 lines.
- Tests, about 40 lines:
  - comments and blank lines are skipped;
  - a missing file means no hint;
  - a list that is too long is cut, with a log line;
  - the value reaches the model (through a fake).
- `deploy/backup.sh` (+3 lines) and `deploy/restore.sh` (+2 lines) carry the file.
- Docs:
  - a short section in `deploy/README.md`;
  - SPEC 2.3 lists `vocabulary.txt` in the data volume;
  - plan 5.3.

**Recommendation: A, passed as `hotwords`.** It reaches every window of a long note,
an edit takes effect on the next note, names stay out of the repository, and no rule
changes: the worker still has no network. If editing over SSH proves too slow in
daily use, D can come later.

Sources: https://github.com/SYSTRAN/faster-whisper/blob/master/faster_whisper/transcribe.py
(docstrings, `get_prompt`, `generate_segments`; the same code is in the installed
1.2.1); https://pypi.org/project/faster-whisper/ (1.2.1, 2025-10-31, as in uv.lock).
The faster-whisper README mentions neither option.

---

## 5. Approve expo-asset and expo-dev-client in SPEC 2.2

**What it is.** Both are installed and listed in the app.json plugins. Neither is in
SPEC 2.2. CLAUDE.md and app/README say adding them is your call.

- **expo-asset 58.0.21.** expo-audio 58.0.12 lists it under `peerDependencies`
  (checked in `app/node_modules`). The `expo` package already depends on expo-asset
  ~58.0.21, so it is in the app either way. Naming it directly satisfies the peer
  requirement and `expo-doctor`.
- **expo-dev-client 58.0.22.** Expo's docs say a development build "includes the
  expo-dev-client library", and SPEC 2.2 asks for a development build. The launcher's
  README says: "Release builds of your application will not change other than the
  addition of a few header files." Your phone runs the Release build (the default in
  `app/scripts/ios-device.sh`), so the daily app carries no developer tools.
  `ios-device.sh debug` uses them.

**Why it matters day to day.** Nothing changes in daily use. It is paperwork. It
removes a standing exception from CLAUDE.md, so reviews stop flagging these two.

**Options.**

- **A. Approve both.** Costs nothing.
- **B. Approve expo-asset only, and remove expo-dev-client.** Then the app is no longer
  a development build. SPEC 2.2 would change to "a Release build installed from Xcode",
  and the debug mode of ios-device.sh goes. It saves nothing in the Release app.
- **C. Reject both.** Not workable for expo-asset: `expo` depends on it, and
  expo-audio requires it.

**What changes if approved.**

- SPEC 2.2 library line: two more names, each with its reason.
- SPEC 11: a change entry, about 2 lines.
- CLAUDE.md, "Working in app/": the bullet gets about 3 lines shorter.
- app/README: the last paragraph gets shorter.
- No code.

**Recommendation: approve both (A).**

Sources: https://docs.expo.dev/develop/development-builds/introduction/ ;
https://docs.expo.dev/versions/latest/sdk/dev-client/ ;
https://github.com/expo/expo/tree/main/packages/expo-dev-launcher (README quote read
from the installed package). Expo's expo-audio page does not mention expo-asset; the
peer requirement comes from expo-audio's package.json.

---

## 6. The MCP server's outbound-traffic limit (SPEC 10.10)

**What it is.** SPEC 6 says the MCP server reaches only GitHub and claude.ai. SPEC
10.10 says this is not enforced, because a Docker network reaches either the whole
internet or nothing. So the Claude-side network has full internet (see the comment in
`deploy/compose.yaml`). The plan needs an answer before step 2.1, the first real
sign-in.

These are the calls it makes, read from FastMCP 4.2.4 in `server/.venv`:
- `github.com/login/oauth/access_token` (sign-in);
- `api.github.com/user` (the account check, cached for 5 minutes);
- Claude's client-ID URL on claude.ai (sign-in only).

**Why it matters day to day.** notes.db holds the whole diary. The MCP container could
be taken over, for example through a bug in FastMCP or a bad dependency. The read-only
mount stops changes, but not copying the data out. An outbound limit means the
container can talk only to GitHub and claude.ai. When it works, you notice nothing.
If the limit breaks, Claude cannot sign in or check the account (once the 5-minute
cache runs out). Uploads are not affected.

**Options.**

- **A. Leave it open, and say so in SPEC 6 and 10.10.** Costs nothing. Risk: a
  container that is taken over can send the data anywhere.
- **B. A small outbound proxy with an allow-list of host names.** For example
  tinyproxy: its site gives a memory footprint "around 2 MB". `FilterDefaultDeny Yes`
  turns its filter into an allow-list, and `ConnectPort 443` limits the port. Squid
  also works, but is heavier.
  - `claude_side` becomes internal (Caddy, the MCP server, the proxy).
  - A new network with internet access carries Caddy's public ports and certificate
    requests, and the proxy's way out.
  - The MCP container gets `HTTPS_PROXY=http://<proxy>:8888` and
    `FASTMCP_SSRF_TRUST_PROXY=true`.
  - FastMCP's GitHub calls use httpx2 clients with the default settings, which follow
    `HTTPS_PROXY` (checked in the source). Its fetch of Claude's client ID uses the
    proxy only when `FASTMCP_SSRF_TRUST_PROXY` is on. FastMCP warns that its own
    address checks are then skipped, and that the protection depends on the proxy's
    limits.
  - The MCP server only has to find the proxy by name. Names already resolve on an
    internal network: Caddy reaches `api` on the internal `app_side` network.
  - Costs €0, a few MB of memory, and one more image to keep updated.
  - Risk: it is a new component (a fifth container), so the spec changes. If the
    proxy stops, Claude loses access to the notes, but the app does not.
- **C. Firewall rules on the server, by IP address** (Docker's `DOCKER-USER` chain).
  The MCP container gets a fixed address, and only GitHub's and claude.ai's addresses
  on port 443 are allowed.
  - GitHub writes: "We do not recommend allowing by IP address." Its addresses change
    "from time to time".
  - Anthropic publishes fixed addresses for the API and the Console. I could not
    confirm that they cover claude.ai.
  - The rules must be applied again after Docker restarts. Docker's nftables backend
    is still experimental.
  - Costs €0, but it is fragile: it breaks silently when an address changes.
- **D. Outbound rules in the Hetzner Cloud Firewall.** These go by IP address and
  apply to the whole server. They would also block the backups, updates, image pulls
  and certificates. Not workable alone.

**What changes if B is approved.**

- `deploy/compose.yaml`: one more service, one more network, and `claude_side` becomes
  internal. About 25 lines.
- `deploy/egress/`: a Dockerfile (Alpine with a pinned tinyproxy, about 6 lines) and
  its config (about 15 lines).
- `deploy/mcp.env.example`: 2 more lines.
- `deploy/check.sh`, about 20 more lines. It checks that the MCP server:
  - reaches api.github.com through the proxy;
  - cannot reach any other host;
  - cannot connect directly.
- Docs:
  - SPEC 2.3 (five containers, the networks), 6, 10.10 (now settled), and a change
    entry in 11;
  - the architecture.md diagram;
  - CLAUDE.md, "Working in deploy/".
- Test it on the laptop first, with the dummy sign-in from step 2.1.

**Recommendation: B.** It is the only option that keeps the spec's limit by host name
without chasing lists of addresses, and it is free. Approve it as a new component, or
choose A and write the gap into the spec.

Sources: https://docs.docker.com/reference/compose-file/networks/ (`internal`);
https://docs.docker.com/engine/network/firewall-iptables/ (`DOCKER-USER`);
https://docs.docker.com/engine/network/packet-filtering-firewalls/ (nftables
experimental); https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/about-githubs-ip-addresses ;
https://platform.claude.com/docs/en/api/ip-addresses ; https://tinyproxy.github.io/ ;
https://docs.hetzner.com/cloud/firewalls/overview/ .

Not confirmed: whether tinyproxy's domain filter matches HTTPS (CONNECT) requests by
host name. Its docs imply that it does; check.sh would test it.

---

## 7. Audio retention (SPEC 9 open question). OWNER DECIDES

This is a reserved open question. Below are the facts and the options, with no
recommendation.

**Facts.**

- Audio is about 0.25 MB a minute (SPEC 7): about 2.7 GB a year at 30 minutes a day,
  and 5.5 GB a year at 60.
- The server disk is 40 GB. SPEC 9: roughly 6 years at 60 minutes a day.
- B2 costs $6.95 per TB per month (about $0.007 per GB). The first 10 GB are free,
  there is no minimum storage period, and downloads are free up to 3 times the stored
  data. Hidden and old versions count as stored data until they are deleted.
- Today nothing expires. `deploy/backup.sh` syncs without `--delete`, the key cannot
  delete, and the bucket keeps every version. Deleting a note in the app does not
  remove its audio or its text from B2.
- **The old database copies add up.** Every night `backup.sh` uploads a full copy to
  `db/<date>/notes.db`, and keeps them all.
  - I measured the growth with the repository's schema and made-up text: 100 notes a
    day at about 140 words per spoken minute, which is on the high side. notes.db
    grows about 0.10 MB a day at 30 minutes, and 0.15 MB a day at 60.
  - Each night stores the whole file again, so the copies grow fast: at 60 minutes a
    day, about 10 GB in year 1, 90 GB by year 3 and 250 GB by year 5.
  - SPEC 7's "B2 stays free for about two years" counts only the audio.
  - Every old copy also keeps the text of notes you delete later.
- B2 lifecycle rules work by file-name prefix ("days from uploading to hiding", "days
  from hiding to deleting"), and B2 applies them itself once a day. So expiring files
  should not need delete rights for the server's key. The rule is a bucket setting you
  make in B2; the docs do not discuss keys.

**B2 storage and cost at 60 minutes a day.**

| End of year | Audio | All nightly DB copies | Last 30 DB copies | B2 a month: keep everything (today) | B2 a month: all audio + last 30 copies |
|---|---|---|---|---|---|
| 1 | 5.5 GB | 10 GB | 1.6 GB | $0.04 | $0.00 |
| 2 | 10.9 GB | 40 GB | 3.3 GB | $0.28 | $0.03 |
| 3 | 16.4 GB | 90 GB | 4.9 GB | $0.67 | $0.08 |
| 5 | 27.4 GB | 250 GB | 8.2 GB | $1.86 | $0.18 |

At 30 minutes a day, the audio is half of this and the database copies about two
thirds. Keeping everything costs about $1.22 a month by year 5. The database figures
come from a simulation, so real sizes will differ.

**Options for the audio.** These can be combined with an option for the database
copies below.

- **A1. Keep all audio forever, on the server and in B2 (today).**
  - You can always replay a note, or transcribe it again with a better model.
  - The disk fills in about 6 years at 60 minutes a day. Then you need a bigger server
    or a Hetzner Volume (about €0.05 per GB a month on Hetzner's pages; the 2026 price
    is not confirmed).
  - The audio alone costs about $0.12 a month in B2 by year 5.
  - No code changes.
- **A2. Keep all audio in B2, but delete it from the server after N months.**
  - The server disk stays small. Old notes keep their text but cannot be played in the
    app.
  - Code, about 100–150 lines:
    - a nightly cleanup that deletes only after a backup that says "ok";
    - `GET /notes/{id}/audio` answers "archived", and the app shows it;
    - `restore.sh` stops checking archived files.
  - Spec: 1 ("I can play…"), 2.3, 4.3.
- **A3. Delete audio everywhere, N days after the note is done.** The transcripts are
  kept forever.
  - Storage stays bounded at N days of audio.
  - After N days you can no longer replay a note, check a wrong transcript against the
    voice, or transcribe it again.
  - Code: a cleanup on the server (about 60 lines plus tests), a B2 lifecycle rule on
    `audio/` (a setting in B2), and the app shows "audio expired".
  - Spec: 1, 2.3, 4.5.
- **A4. Delete audio only when you delete the note, and in B2 too, N days later.**
  - This matches what "delete" means in the app, and keeps N days to undo a mistake.
  - Code: `backup.sh` uses `sync --delete`, so B2 hides the file. A lifecycle rule
    deletes hidden files after N days. About 5 lines plus docs.
  - Not confirmed: whether the list-and-write key may hide files.
  - Spec: 4.5, 9.

**Options for the database copies.**

- **D1. Keep every nightly copy (today).** Costs as in the table. The text of deleted
  notes stays in B2 forever.
- **D2. Keep the last N nightly copies.** A B2 lifecycle rule on `db/`: hide each copy
  N days after upload, and delete it 1 day after hiding. No code. With N = 30 this
  stays at a few GB.
- **D3. Keep the last N nightly copies, plus one a month forever.** `backup.sh` also
  writes the first copy of each month under `db-monthly/` (about 5 lines). The
  lifecycle rule covers only `db/`.
- Whatever you choose: gzipping each copy before upload made the simulated database
  about 2.5 times smaller. Real text may differ.

A fact for the privacy side: with A1 and D1, deleting a note removes it from the
server, the app and Claude, but not from B2. Anyone who can sign in to the B2 account
can still read it.

**Owner decides.** I make no recommendation, per SPEC 9 and CLAUDE.md.

Sources: https://www.backblaze.com/cloud-storage/pricing ;
https://www.backblaze.com/docs/cloud-storage-lifecycle-rules ;
https://www.backblaze.com/apidocs/s3-delete-object ;
https://docs.hetzner.com/cloud/volumes/overview . Database growth was measured on
2026-11-29 with the schema in `server/diary/core/migrations/` and synthetic text.
