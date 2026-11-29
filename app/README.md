# Voice diary app

The iPhone app of SPEC section 2.2: Expo SDK 58 (React Native 0.88), strict
TypeScript, development build. Four screens:

| Screen | What it does |
|---|---|
| Record | Hold to record, release to stop. Double-tap to keep recording hands-free, then tap to stop. A recording goes on while another tab is open; Play in a note waits until it stops. Shows how many clips are waiting to upload. |
| Notes | Notes by day, newest day first, each day in order. Clips still on the phone are in the list too. Pull to refresh; older days load as you scroll. |
| Note detail | Play the audio, correct the text, delete the note, or retry a failed transcription. For a clip still on the phone: send it again or discard it. |
| Settings | The server address and token (kept in the iOS keychain), a connection test, and the clips the server refused. |

## How a clip gets to the server

1. Recording starts: a queue row (id, start time, time zone) and a small
   `<id>.json` file with the start time and zone are written first, then expo-audio
   records AAC, mono, 16 kHz, 32 kbps straight into
   `<documents>/ExpoAudio/<id>.m4a`. Clips under 500 ms are dropped, and recording
   stops by itself at 30 minutes.
2. Recording stops: the row gets the length and joins the queue.
3. The queue sends one clip at a time, oldest first. For now it uses the app's own
   connection, not iOS's background transfer: expo-file-system 58.0.15 crashes on
   the first background upload (SPEC 9, change 27).
   - 201 or 200, with this clip's note in the answer: the server has it. The row
     goes, then the file. A 201 or 200 about anything else counts as no answer.
   - 400, 409, 413, 415 or 422: the clip is parked. The file stays, Settings lists
     it, and the next clip goes.
   - Anything else: it tries again after 5 s, 10 s, 20 s … up to 5 minutes, and never
     gives up. A clip waiting for a retry holds back the clips behind it, so they
     arrive in order. 401, 403 and 404 also show a warning about the settings.
   - An upload with no answer after 2 minutes plus 1 minute per MB (about 9 minutes
     for a 30-minute clip) is stopped and counts as no answer. Saving a new address
     or token stops an upload still waiting, and the clip goes again at once.
4. At every launch the rows and files are compared: a file without a row gets one
   again, with its real time and zone from `<id>.json` (or parked for me to check, if
   that file is gone too); a row without a file is flagged; and a recording cut off
   by the app stopping is queued, or flagged if its file is not in the clips folder
   (Expo Go records elsewhere). Such a recording is also looked for whenever the app
   comes back to the front.

The queue runs after each recording, when the app starts, and when it comes back to
the front. iOS runs no timers for a suspended app, so retry delays only count while
the app is open. An upload stops when iOS suspends the app; the clip is then sent
again the next time it opens, and the server answers 200.

## Work on it

Node 24, from Homebrew's `node@24`. Homebrew keeps that version off the PATH, so in
a new Terminal: `export PATH="/opt/homebrew/opt/node@24/bin:$PATH"` (or put that line
in `~/.zprofile`). The scripts in `app/scripts/` find it by themselves. In `app/`:
`npm ci`, then `npm run check` (types and tests) and `npx eslint src`.

Without Node on the Mac, the same checks run in Docker from the repository root. Its
Linux `node_modules` stays in a Docker volume, apart from the Mac's:

```sh
docker run --rm -v "$PWD/app":/app -v voice-diary-app-node-modules:/app/node_modules -w /app node:24-trixie-slim sh -c 'npm ci && npx tsc --noEmit && npx eslint src && npx jest'
```

Always add libraries with `npx expo install <package>`, so the versions match SDK 58.

## Try it on the iPhone with the laptop as the server

No Xcode, no Apple account and no cloud server, only a free Expo account: the Expo Go app on the iPhone,
and the server running in Docker on the Mac. The phone must be on the same Wi-Fi.

1. `deploy/lan.sh` from the repository root. It lets Caddy also answer at
   `https://<the Mac's Wi-Fi address>` and prints the address and the token.
2. Once, on the iPhone: AirDrop `deploy/lan/caddy-root.crt` to it and install the
   profile (Settings, "Profile Downloaded"). Then Settings, General, About, Certificate
   Trust Settings: turn on full trust for "Caddy Local Authority". Without this, the app
   cannot reach the server over HTTPS.
3. Install Expo Go from the App Store. Make a free Expo account (expo.dev/signup) and
   sign in to it in Expo Go (the account icon, top right). On a real iPhone, Expo Go
   opens a project only when it and the Expo CLI use the same account.
4. Once, on the Mac: `app/scripts/expo-go.sh login`. Open the link it prints in the
   browser and sign in with the same account (Google sign-in works). The sign-in is
   kept in `~/.expo`. (`app/scripts/expo-go.sh whoami` shows who is signed in.)
5. `app/scripts/expo-go.sh`, then scan the QR code with the iPhone's camera.
6. In the app's Settings: the address and token from step 1, "Test connection", "Save".
   Then record.

When the trial is over, remove the profile from the phone (Settings, General, VPN &
Device Management), so the phone stops trusting this laptop's certificate authority.
`deploy/lan.sh off` puts Caddy back to normal. Expo Go cannot record with the screen
locked and does not open `voicediary://` links; the real build below can. If the phone
cannot reach the Mac (some office networks block devices from seeing each other), join
the Mac to the iPhone's hotspot and run both scripts again.

## Put it on the iPhone

It needs its own build, because expo-audio's background recording, the background
upload and the keychain are native code. Decided on 2026-11-23 (SPEC 9): Xcode on
this Mac with a free Apple ID, so the install expires after 7 days and I reinstall.

Once: Xcode from the App Store (open it once), my Apple ID in Xcode, Settings,
Accounts, and Node 24 (`brew install node@24 cocoapods`). Then, with the iPhone
plugged in, unlocked and trusting the Mac:

```sh
app/scripts/ios-device.sh
```

It builds the Release version, which carries its own code and runs without the Mac,
and installs it. The first time, on the iPhone: turn on Developer Mode (Settings,
Privacy & Security, then restart), and trust my developer certificate (Settings,
General, VPN & Device Management). Every 7 days: plug in and run it again; the app
keeps its data.

The bundle identifier is `dev.voicediary.personal` in `app.json`. Change it if Apple
says it is taken. `app/ios` is generated by the build and not committed.

Then, in the app's Settings: the address `https://api.<domain>` and the `APP_TOKEN`
from the server's `deploy/api.env`. Press "Test connection", then "Save". On the
laptop trial the address is `https://<the Mac's Wi-Fi address>` from `deploy/lan.sh`,
and iOS asks once to allow the local network.

If the $99-a-year Apple Developer Program is ever worth it, the 7-day limit goes away
(`npx eas-cli@latest build --platform ios` then builds in the cloud).

## Quick trigger

`voicediary://record` opens the app and starts a hands-free recording (step 3.7):

1. In the Shortcuts app, make a shortcut with one action, "Open URLs", set to
   `voicediary://record`.
2. In the iOS Settings app, under Action Button, choose "Shortcut" and pick it.

A Lock Screen button of its own needs an App Intent, which takes `expo-app-intents`
or `@bacons/apple-targets`. The plan says to ask before adding either, so it is not
built.

## Not built, and why

- **Starting the queue the moment the network returns** needs a network library
  such as `expo-network`, which is not in the spec's library list. The queue instead
  runs when the app comes to the front, and its retries continue while it is open.
- **Waking the app in the background** (`expo-background-task`) is optional in the
  plan and also not in the list.
- **Navigation** is plain React state, because no navigation library is in the list.

Beyond the spec's list there are only two packages, both needed by it: `expo-asset`, a
required peer of expo-audio (`expo-doctor` fails without it), and `expo-dev-client`,
which makes the development build the spec asks for. Adding them to SPEC 2.2 is the
owner's call.
