> **Proposal for my decision, not approved.** Written on 2026-11-29. Where it differs from
> `docs/SPEC.md`, the spec wins until I approve a change.

# Proposal: a Bluetooth button that records

**Status:** a proposal for the owner to approve. Nothing is built. No file in the
repository was changed.
**Date:** 2026-11-29. Facts were checked on that date against Apple's documentation,
Apple engineers' answers on the developer forums, and vendor pages (section 13).

The marks in this document:

- **Checked:** Apple's documentation says so, or an Apple engineer (DTS) said so on the
  developer forums, or the vendor's own page says so.
- **Reported:** other developers or users say so. Apple has not confirmed it.
- **Estimate:** my own estimate. Nobody has measured it.
- **Not confirmed:** I found no source.

## 1. Summary

- iOS does not let an ordinary app *start* a recording while it is in the background.
  A locked phone counts as background. Only CallKit, LiveCommunicationKit and the
  Push to Talk framework may do it (Checked, DTS, February 2026).
- The CallKit way around this is being closed (Checked, DTS, August 2025). Push to
  Talk needs the paid Apple Developer Program. A free Apple ID cannot sign it
  (Checked, Apple's capability table).
- So with the free Apple ID, no Bluetooth button can make the iPhone start recording
  behind the lock screen. The one exception keeps the microphone running all day
  (option D2), which has real costs.
- A recorder with its own microphone and storage (option E) does not depend on that
  iOS rule. It costs about $30–40 once. It can keep the server exactly as it is. It is
  the most work to build.
- **Recommended first step:** a bench prototype of E for about $30. It proves the
  audio format and the mic quality against the existing API before any app or spec work.
- **If the owner chooses to pay $99 a year** (SPEC 10.9 is the owner's decision): a
  $2–5 BLE key fob and Push to Talk. This is less build work, and it also ends the
  7-day reinstall.

## 2. What the project has today

- SPEC 2.1: hold to record on the iPhone. A quick trigger opens the app. "A dedicated
  Bluetooth device is future work." SPEC 8 lists "Bluetooth recorder device" in Phase 6.
- `docs/architecture.md`, diagram 1, already draws "Bluetooth recorder (later)" with a
  dashed line to the iOS app.
- The app uses Expo SDK 58. expo-audio records AAC in .m4a, mono, 16 kHz, 32 kbps.
  `enableBackgroundRecording` is on, so a recording that starts in front keeps going
  when the phone locks.
- `voicediary://record` opens the app and starts a hands-free recording. The Action
  Button runs it through a Shortcut. From a locked phone, iOS asks for Face ID first
  (my understanding; Not confirmed. Phase 3 measures this trigger).
- SPEC 10.8 (the brief called it 9.8): recording without opening the app needs a Live
  Activity and Swift. It is still open, and this proposal does not settle it.
- The upload API, `POST /v1/notes` (multipart), takes these fields: `id` (UUID v4),
  `recorded_at` (ISO 8601 with an offset), `timezone` (an IANA name), `duration_ms`
  (500 ms to 30 minutes) and `audio` (at most 20 MB, and it must decode with PyAV). The
  server stores the file as `audio/YYYY/MM/<id>.m4a` and serves it as `audio/mp4`
  (`server/diary/api/app.py`).
- The free Apple ID ("Apple Developer" column in Apple's table) can sign Background
  Modes and App Groups. It cannot sign Push to Talk, Push Notifications,
  Siri or Communication Notifications (Checked).

## 3. The iOS rule that decides most options

1. **No recording starts in the background.** An Apple engineer (DTS) answered a
   developer who had a BLE button and wanted it to start an `AudioRecordingIntent`:
   "No, at least not within the 'general' audio API. There's a privacy block in place
   that prevents recording sessions from activating in the background. Our voice
   communication APIs (CallKit, LiveCommunicationKit, and the PushToTalk framework) do
   allow this … they can't be used for any other purpose." HFP mode on the accessory
   "doesn't really change anything" (Checked, thread 816408, February 2026).
2. **The failure has existed since iOS 12.4.** Starting a recording in the background
   fails with `cannotStartRecording` (561145187). The system log says the app "is in
   the background and doesn't have the entitlement to start recording in the
   background" (Reported, thread 120038).
3. **A recording that started in front may continue.** That is what the `audio`
   background mode is for. The app already relies on it.
4. **CallKit is not a way out.** DTS: "Reporting an outgoing call from the background is
   ONLY supported by CallKit as a compatibility solution for PushToTalk apps." Then:
   "We are ACTIVELY shutting down the PTT workarounds … the fact this works in iOS 26 is
   an accidental oversight" (Checked, thread 793663, July and August 2025).
5. **Push to Talk is the sanctioned path.** The app "can only begin a transmission when
   in the foreground, or following a CoreBluetooth event, such as when a wireless
   accessory button triggers a CoreBluetooth characteristic change" (Checked,
   `requestBeginTransmitting` documentation). It needs the paid program (section 2).
6. **AudioRecordingIntent (iOS 18) does not take a Bluetooth trigger.** The system runs
   App Intents from Shortcuts, the Action Button, Controls and Siri, not from a BLE
   event (the DTS answer in point 1). Developers also report that it fails to start
   from a cold background, even from the Action Button (Reported, threads 815725 and
   836958). That question belongs to SPEC 10.8.

## 4. Option A: a cheap HID clicker or camera-shutter remote

**What it is.** A $3–10 remote such as the "AB Shutter 3" (Estimate; prices vary by
listing). It pairs as a Bluetooth keyboard and sends Volume Up (HID consumer usage
0xE9). The Android button sends Enter (Reported).

**What an app can receive:**

- **In front:** key presses through UIKit (`UIPress.key`) or GameController
  (`GCKeyboard`). Volume changes can be watched on `AVAudioSession.outputVolume` with
  key-value observing (Checked, Apple docs). React Native and Expo expose neither, so it
  needs a small Swift module.
- **In the background:** none. On iOS, GameController ignores
  `shouldMonitorBackgroundEvents`, so it forwards no input until the app is in front
  (Checked). UIKit sends key presses only to the app on screen (standard UIKit
  behaviour).
- **While the app is already recording in the background:** the app is running, so it
  might see the volume change and stop the clip (Not confirmed; it needs a test).
- **Locked, not recording:** the app is suspended. A press only changes the volume.
- **The camera route does not apply.** `AVCaptureEventInteraction` (iOS 17.2) turns
  hardware buttons into capture events, but "the system sends capture events only to
  apps that actively use the camera" (Checked).
- **Accessibility mappings:** Full Keyboard Access can map a key to a Shortcut on an
  iPad (Reported). It is Not confirmed on iPhone. Such a Shortcut can do no more than
  the Action Button does now.

**Side effects.** Every press changes the volume. While a remote is connected, iOS
treats it as a hardware keyboard, and the on-screen keyboard can stop appearing
(Reported, common). Some remotes sleep and drop the connection (Reported).

| Locked screen | Press to recording | Hardware | Effort | Native code |
|---|---|---|---|---|
| No | As fast as the screen button, only while the app is in front (Estimate) | $3–10 | 1–2 days (Estimate) | A Swift module for key or volume events |

**New spec items:** a native module, and a second trigger in SPEC 2.1.
**Risks:** volume side effects and keyboard capture, for almost no gain.
**Verdict:** not worth building.

## 5. Option B: headset or AirPods controls

- **Remote commands go to the Now Playing app.** "Your app must be the Now Playing app.
  An app doesn't receive remote control events until it begins playing content"
  (Checked, Apple docs). The diary app plays nothing while it waits.
- **Becoming Now Playing has costs.** The app would have to keep playing (silent) audio
  in a session that does not mix with other apps. That stops the owner's music and
  podcasts, and AirPods presses would then control the diary instead of the music
  (my inference from the docs).
- **Even as Now Playing, the background block stays.** DTS describes setting the Now
  Playing state to "playing" to get past the block, but only for Push to Talk's
  `requestBeginTransmitting` (Checked, thread 850343, October 2026).
- **Bluetooth headset "play" does not start Push to Talk.** Apple turned that off
  because "the vast majority of car head units automatically issue a 'play' command
  when the accessory attaches" (Checked, DTS, thread 850343). Wired headsets and
  CarPlay do start and stop Push to Talk transmissions (Checked, Push to Talk guide).
- **AirPods "press to mute" (iOS 17)** reaches apps that register for
  `AVAudioApplication.inputMuteStateChangeNotification` (Checked, WWDC23 session 10233).
  It needs the microphone already running, so it is the always-armed idea of D2 with
  AirPods as the button. It is designed for calls. Not confirmed for a recording app.
  Using the AirPods mic also switches them to the lower-quality call profile (HFP).
- **The iOS 26 AirPods camera remote** works only with camera apps (Checked, Apple
  support page and the `AVCaptureEventInteraction` note).
- **Expo:** expo-audio exposes no remote commands, so this needs Swift too.

| Locked screen | Press to recording | Hardware | Effort | Native code |
|---|---|---|---|---|
| No (start) | Not applicable | $0 (headphones already owned) | 2–3 days (Estimate) | Swift (MPRemoteCommandCenter, audio session) |

**Breaks:** other audio apps, because the diary takes over Now Playing.
**Verdict:** not viable on its own. A wired headset is useful inside D1.

## 6. Option C: a smart button such as Flic 2

- **The product:** a BLE button, about $35–40 a button (Estimate; a 2020 article put it
  at $40 in a kit; current listings vary). No hub is needed for phone use.
- **Through the Flic app:** the App Store listing names HTTP requests, IFTTT, Zapier and
  smart-home actions. It does not name Shortcuts (Checked, listing). Users point it at a
  URL such as `shortcuts://run-shortcut?name=…`, or it could point at
  `voicediary://record`.
- **On a locked phone:** "When I press the flic while the screen is off/locked, there
  is only a notification that flic wants to open an URL. I need to press that
  notification … and unlock the screen with face id" (Reported, iOS 13.2, Flic
  community). Users say the same happens when another app is in front. Not confirmed
  on iOS 26.
- **The chain is press, banner, tap, Face ID, app opens, recording.** That is about 3–6
  seconds (Estimate). It is slower than the Action Button, which is free and already
  built.
- **TapShorts,** a third-party app, links Flic 2 to Shortcuts. It is free for one button
  and $1.99 a month for more press types (Reported). Users still had to unlock, and it
  is not sold in every region (Reported).
- **The official Flic 2 SDK** (`flic2lib-ios`) lets *our own* app pair the button and get
  presses in the background with "Uses Bluetooth LE accessories" and
  `background: true` (Checked, Flic's tutorial). That makes Flic 2 a well-made,
  ready-made button for D1 or D2. Not confirmed: whether one button can serve the Flic
  app and our app at the same time.

| Locked screen | Press to recording | Hardware | Effort | Native code |
|---|---|---|---|---|
| Only after tapping a banner and Face ID (Reported) | 3–6 s (Estimate) | about $35–40 | None, it is only configuration | None |

**Verdict:** as a URL trigger, no. As the button for D1, yes.

## 7. Option D: a BLE button that talks to the app (Core Bluetooth)

**Hardware choices:**

- An "iTag" anti-loss key fob, about $2–5 (Estimate). Its button sends a notification
  (value 0x01) on characteristic FFE1 of service FFE0 (Reported, ESPHome and
  reverse-engineering write-ups). Some models beep, or switch off after a while
  (Reported).
- A Seeed XIAO nRF52840 board ($15.90, Checked) with a button and our own firmware.
- A Flic 2 through its SDK (section 6).

**What iOS does with it:**

- **Waking the app:** with the `bluetooth-central` background mode, iOS wakes a
  suspended app "when a peripheral sends updated characteristic values". The app has
  "around 10 seconds". State restoration relaunches the app if the system ended it
  (Checked, Core Bluetooth programming guide, an archived page). A locked phone is just
  background here. If the owner force-quits the app, iOS does not relaunch it for
  Bluetooth (Not confirmed in current docs; widely reported).
- **Recording in that wake:** blocked for ordinary apps (section 3).

### D0: the free Apple ID, no workarounds

The button can start a recording only while the app is in front. It can stop a
recording at any time, because the app runs while it records. On a locked, idle phone
the app could only post a local notification ("tap to record"), which is the Flic
experience again. Low value.

### D1: Push to Talk ($99 a year)

- **Flow:** the press sends a BLE notification. The app wakes and calls
  `requestBeginTransmitting`. The system activates the audio session and calls
  `didActivate`, which "allows for recording audio even if the app is in the
  background" (Checked, Push to Talk guide).
- **DTS on BLE triggers:** "The system uses Bluetooth authorization to confirm that
  you're 'allowed' to trigger requestBeginTransmitting from that background, after
  which activation proceeds exactly as it would in the foreground." The app should call
  `beginBackgroundTask` on the BLE event. It should record with AVAudioEngine, because
  "AVAudioRecorder does its own activation, which will then break the PTT system"
  (Checked, thread 804205, October 2025).
- **What it needs:** the Push to Talk capability, the Push Notifications capability,
  the `push-to-talk` and `bluetooth-central` background modes, and microphone access
  (Checked, Push to Talk guide). The free Apple ID cannot sign the first two (Checked).
- **Setup:** the owner joins a "channel" once, in front, with a tap. "A person can only
  join a channel when a PTT app is running in the foreground." The system restores the
  channel after a relaunch (Checked). Only one Push to Talk channel can be active on the
  phone at a time (Checked).
- **Extras:**
  - The system's Push to Talk interface can be reached from the Lock Screen (Checked,
    WWDC22 session 10117). That gives a Talk button with no device at all. It touches
    SPEC 10.8, so it is the owner's call.
  - The system plays its own start and stop sounds, and they cannot be changed
    (Checked). That sound is the "recording now" cue.
  - The paid program also ends the 7-day reinstall (SPEC 10.9).
- **Limits and reports:**
  - Transmission fails during a cellular call (Checked).
  - One developer got an error on a background request that a short delay fixed
    (Reported, thread 707611).
  - Another got noisy audio from a BLE start until they stopped touching the audio
    session themselves (Reported, thread 804205).
  - With the phone in a pocket, the mic may sound muffled (Not confirmed; test it with
    Whisper).
- **Expo side:** a local Expo module in Swift does Core Bluetooth, Push to Talk and
  AVAudioEngine. It writes AAC .m4a, 16 kHz, mono, 32 kbps (the SPEC 2.2 format) and
  hands the file to the existing queue through the same "started"/"finished" steps.
  A JavaScript BLE library is not enough here, because the press has to reach
  `requestBeginTransmitting` in native code during the short wake.
- **Latency:** a BLE notification takes tens of milliseconds. Then the wake, the audio
  activation and the chirp follow: about 0.5–1.5 s in total (Estimate). The owner
  speaks after the chirp.

### D2: an always-armed microphone (free Apple ID)

- **Flow:** the app starts audio input while it is in front, which is allowed. It keeps
  the input running in the background, because the `audio` mode is already on. It holds
  only a few seconds in memory. A BLE press (or an AirPods mute toggle) marks the start
  and the end, and the app saves that slice as a clip, even with about 1 s from before
  the press.
- **Gains:** it works on a locked phone while armed, and recording starts at once.
- **Costs:**
  - The orange mic dot shows all day.
  - Battery use is Not measured.
  - The microphone is live all day, though nothing is kept between presses.
  - A phone call, Siri or another app that records ends the session, and iOS will not
    restart it in the background (Reported, thread 120038). The button then stops
    working silently until the app is opened. A local notification could warn the
    owner (local notifications need no paid capability; Not confirmed for this case).
  - Whether music can keep playing depends on a mixable session (Not confirmed).
- **Expo side:** a Swift module (AVAudioEngine and Core Bluetooth). It changes the
  recording design in SPEC 2.1 and 2.2 more than any other option.

### The Expo library and signing

- `react-native-ble-plx` 3.5.1 (npm, February 2026) has an Expo config plugin. `modes:
  ["central"]` adds the background mode. `bluetoothAlwaysPermission` sets
  `NSBluetoothAlwaysUsageDescription`. `restoreStateIdentifier` turns on state
  restoration (Checked, README).
- Its compatibility table stops at React Native 0.74 and Expo 51. Support for SDK 58
  and React Native 0.88 is Not confirmed.
- It is not in the SPEC 2.2 library list, so the owner must approve it first.
- For D1 and D2, I would leave it out and do Bluetooth inside the same Swift module.
- Signing: `bluetooth-central` and `audio` are background modes, which the free Apple ID
  can sign (Checked). Push to Talk and Push Notifications are not (Checked).

| Variant | Locked screen | Press to recording | Hardware | Yearly | Effort | Native code |
|---|---|---|---|---|---|---|
| D0 | No (start) | App in front only | $2–5 | $0 | Small | BLE only (a library or Swift) |
| D1 | Yes (per Apple's docs; needs a test) | 0.5–1.5 s (Estimate) | $2–5, or a Flic 2 | $99 | About 3–5 days (Estimate) | Swift: Core Bluetooth, PushToTalk, AVAudioEngine |
| D2 | Yes, while armed | About 0 s, with pre-roll | $2–5 | $0 | About 5–8 days (Estimate) | Swift: AVAudioEngine, ring buffer, Core Bluetooth |

## 8. Option E: a recorder with its own mic and storage

The owner holds the button on the device. The device records with its own mic to its
own storage. The phone plays no part while recording. The clips reach the server later.

### Hardware sketch (prototype)

- **Board:** Seeed XIAO ESP32-S3 Sense, $18.90 (Checked, Seeed). It has 8 MB PSRAM,
  8 MB flash, a digital I2S microphone, a microSD slot (cards up to 32 GB) and LiPo
  charging over USB-C. Deep sleep draws 3 mA on the Sense version (Checked).
- **Parts:** a 400–500 mAh LiPo ($5–8), one push button, and a small vibration motor or
  LED as the "recording" cue ($1–2). A small printed or bought case (Estimate for all).
- **Total:** about $30–40 once (Estimate).
- **Format:** Espressif's `esp_audio_codec` encodes AAC-LC at 16 kHz, mono, 12–160 kbps.
  `esp_muxer` writes AAC into MP4 (Checked, Espressif READMEs). So the device can write
  the SPEC 2.2 format, and the server does not change. Not confirmed: whether that .m4a
  passes the API's PyAV check and plays in the app. That is the first test.
- **Each clip:** a UUID v4 from the hardware random generator, the UTC start from the
  device clock, the IANA time zone the phone last sent, and the length. The device
  saves `<id>.m4a` and `<id>.json`, like the app's own sidecar.
- **Controls:** hold to record and release to stop. A double press locks recording for
  long notes. Clips under 500 ms are dropped, and recording stops at 30 minutes, the
  same rules as SPEC 2.1 and 2.2.
- **Later, a low-power board:** the XIAO nRF52840 Sense ($15.90) has a PDM mic, 2 MB
  flash and draws about 5 µA in deep sleep (Checked, Seeed). The battery would last far
  longer. I found no AAC encoder for it, though. Opus or ADPCM would need conversion in
  the app (Swift) or a server change. 2 MB holds about 8 minutes at 32 kbps (Estimate).
- **Prior art:** open-source wearables such as Omi (MIT licence, nRF firmware) show the
  idea works (Reported). I did not study them for reuse.

### Sync paths

**E1, recommended: Bluetooth to the iPhone app.**

- **The device's GATT service:** list clips, read a clip in chunks, "the app has it"
  (then the device deletes the clip), and write the time and zone.
- **The app's side:** it writes the file and a queue row with the device's id, time,
  zone and length, then sends the acknowledgement. From there the existing queue (SPEC
  2.2) uploads it unchanged.
- **No note is lost:** the device keeps a clip until it gets the acknowledgement. If the
  app gets the same id twice, it acknowledges again without adding a second row. This
  mirrors the server's 200 for the same id.
- **Security:** the link is bonded and encrypted (LE Secure Connections), so another
  phone cannot read the clips. The device holds no server credential.
- **R0, foreground sync:** sync runs only while the app is open in front. No new
  background mode.
- **R1, background sync:** with `bluetooth-central`, iOS wakes the app when the device
  connects or notifies (Checked), for about 10 s each time (Checked). A 1-minute clip is
  about 240 KB. At typical iOS BLE speeds of 20–100 KB/s that takes a few seconds
  (Estimate, not measured).
- **Time zone:** the device cannot tell where it is. It uses the zone the phone sent
  last. If the owner flies and records before the phone reconnects, the zone is wrong.
  That puts rule 5 at risk, so the owner decides how to handle it (section 12).
- **Clock:** the phone sets the clock on every connection. The drift between syncs is
  Not measured.

**E2: Wi-Fi straight to `POST /v1/notes`.**

- The device needs Wi-Fi details, TLS, and the `APP_TOKEN` or a new device token. A new
  token changes SPEC 6 and rule 3.
- It works only on known Wi-Fi or the phone's hotspot.
- It puts a server credential on a device that can be lost.
- Not recommended.

**E3: an off-the-shelf voice recorder.** One costs $20–80 (Estimate). It connects to
the Mac by USB, and an upload script sends the clips. There is no firmware to write, but
it adds a new Mac component. The time zone comes from the recorder's clock, which puts
rule 5 at risk. Every sync needs the cable. Not recommended.

### Fit with the existing API

E1 needs no server change if the device writes AAC .m4a. Every field (id, recorded_at,
timezone, duration_ms, audio) is available. A 30-minute clip is about 7 MB, under the
20 MB limit.

| Locked screen | Press to recording | Hardware | Effort | Native code |
|---|---|---|---|---|
| Yes, the phone plays no part | 0.2–0.5 s wake and mic start (Estimate); faster from light sleep, at a higher idle drain | $30–40 once | The largest: firmware over several weekends, plus app sync (Estimate) | Firmware in C; app BLE sync (a library or Swift); none for R0's format test |

**Battery:** 3 mA in deep sleep gives about a week of standby on 500 mAh, before
recording and Bluetooth (Estimate from the Seeed figure).

**Risks:**

- The firmware effort.
- Battery life.
- The device mic against the phone mic for Whisper (Not measured).
- The limits of background BLE sync.
- A lost device loses its unsynced clips, and the microSD is not encrypted.

## 9. Comparison

| Option | Starts on a locked phone | Press to recording | Hardware | Yearly cost | Build effort | Free Apple ID |
|---|---|---|---|---|---|---|
| A HID clicker | No | App in front only | $3–10 | $0 | Small | Yes |
| B Headset / AirPods | No | Not applicable | $0 | $0 | Medium | Yes |
| C Flic 2 through the Flic app | Only after a tap and Face ID | 3–6 s | about $35–40 | $0 | None | Yes |
| D0 BLE button | No | App in front only | $2–5 | $0 | Small | Yes |
| D1 BLE button + Push to Talk | Yes (needs a test) | 0.5–1.5 s | $2–40 | $99 | Medium | **No** |
| D2 BLE button + armed mic | Yes, while armed | About 0 s | $2–5 | $0 | Medium to high | Yes |
| E1 own recorder, BLE sync | Yes | 0.2–0.5 s | $30–40 | $0 | High | Yes |

All latencies are estimates.

## 10. Recommendation

**First step: an E bench test (R0a), about $30, with no app or spec change.**

1. Buy a XIAO ESP32-S3 Sense, a LiPo cell and a button.
2. Firmware v0: hold to record. It writes AAC .m4a (16 kHz, mono, 32 kbps) and the
   sidecar JSON to the microSD. For the test, the clock is set over USB serial.
3. Copy the card to the Mac. Send each clip with curl to the laptop stack
   (`server/scripts/dev.sh` or `deploy/lan.sh`) as `POST /v1/notes`.
4. Check four things: the server answers 201, the file decodes, Whisper gets the words
   right, and the note plays in the app.
5. If all four pass, the owner approves the spec changes in section 11. Then build R0
   (BLE sync while the app is open), and after that R1 (background sync).

**Why this one:**

- It is the only option that records on a locked phone with the free Apple ID without
  keeping a mic on all day.
- It adds no yearly cost and needs no server change.
- It matches the dashed "Bluetooth recorder (later)" line already drawn in
  `docs/architecture.md`.

**Stop rule:** if the device's .m4a fails the API check, or Whisper does badly with the
device mic, stop and consider D1.

**If the owner would rather build less and pay $99 a year:** D1.

- First step: join the program and buy an iTag ($2–5).
- Build a Swift spike: a Push to Talk channel, a BLE press, recording with AVAudioEngine
  into the SPEC 2.2 format, and a handoff to the existing queue.
- Test it from the locked phone and from the system Talk button.

**Not recommended:**

- A, B and C as triggers, because they do not start a recording on a locked phone.
- D0, because it adds little.
- D2, unless the owner accepts an all-day live mic.

## 11. Spec changes the recommendation needs

None for the bench test R0a, which runs outside the repository. For R0 and R1:

- **SPEC 2.1:** replace "A dedicated Bluetooth device is future work" with "A Bluetooth
  recorder device (2.6) records by itself and hands its clips to the app."
- **SPEC 2.2:** the app also receives clips from the device.
  - Add a BLE library (`react-native-ble-plx` with its config plugin) or a local Swift
    module. Either one needs approval, because of the library-list rule.
  - Add `NSBluetoothAlwaysUsageDescription`. R1 also adds the `bluetooth-central`
    background mode.
  - Handoff rule: the app writes the file and a queue row with the device's id, time,
    zone and length before it acknowledges. After that, the queue rules apply unchanged.
- **New SPEC 2.6, "Recorder device":**
  - The hardware, and the audio format (the same as 2.2).
  - The clip metadata, the storage and the GATT service.
  - Bonding.
  - "A clip is deleted only after the app has acknowledged it."
  - The press rules from 2.1, the 500 ms minimum and the 30-minute cap.
- **SPEC 4.1:** a new step 0 for the device-to-app handoff.
- **SPEC 6:** a new trust boundary between the device and the app, over bonded and
  encrypted BLE. The device holds no server credential.
- **SPEC 7:** a one-off hardware cost of about $30–40. The running cost stays the same.
- **SPEC 8:** split the Phase 6 item into R0 (format test and sync while the app is
  open), R1 (background sync) and R2 (case and battery).
- **SPEC 10:** add the open items in section 12.
- **`docs/architecture.md`:** label the dashed line in diagram 1 "BLE clip sync", and add
  the handoff to diagram 2.
- **`CLAUDE.md`:** possibly a rule that the device deletes a clip only after the app has
  it on disk (the owner's call).
- **No change:** the server, the API, the data model, the lifecycle and the MCP server.

**If D1 is chosen instead:**

- SPEC 10.9 changes to the paid program at $99 a year.
- SPEC 2.2 gains a Swift module (PushToTalk, Core Bluetooth, AVAudioEngine), the Push
  to Talk and Push Notifications capabilities, and the `push-to-talk` and
  `bluetooth-central` background modes.
- A second recording path appears, with the same format and the same queue.
- A new flow: button press, Push to Talk, recording.
- SPEC 6 gains the BLE button bonding.
- SPEC 10.8 may be affected by the Lock Screen Talk button. The owner decides.

## 12. Questions for the owner (not resolved here)

1. Is $99 a year acceptable? That would reverse the SPEC 10.9 decision.
2. Which time zone should the device use when it records before the phone tells it about
   a new zone (rule 5)?
3. Is sync only while the app is open (R0) enough, or is background sync (R1) required?
4. May the app add a BLE library (`react-native-ble-plx`), or should it be a local Swift
   module?
5. Should clips on the device's microSD be encrypted?
6. Is an all-day armed microphone (D2) acceptable at all?

## 13. Sources

Apple, documentation and engineers:

- DTS on the background recording block and BLE triggers (February 2026):
  https://developer.apple.com/forums/thread/816408
- DTS on Push to Talk started from a BLE accessory in the background (October 2025):
  https://developer.apple.com/forums/thread/804205
- DTS on AVRCP play, Push to Talk and the Now Playing state (October 2026):
  https://developer.apple.com/forums/thread/850343
- DTS on CallKit outgoing calls from the background being shut down (2025):
  https://developer.apple.com/forums/thread/793663
- `cannotStartRecording` in the background since iOS 12.4 (reported):
  https://developer.apple.com/forums/thread/120038
- AudioRecordingIntent failing to start from the background (reported):
  https://developer.apple.com/forums/thread/815725 and
  https://developer.apple.com/forums/thread/836958
- A Push to Talk background request error (reported):
  https://developer.apple.com/forums/thread/707611
- Creating a Push to Talk app:
  https://developer.apple.com/documentation/pushtotalk/creating-a-push-to-talk-app
- `requestBeginTransmitting(channelUUID:)`:
  https://developer.apple.com/documentation/pushtotalk/ptchannelmanager/requestbegintransmitting(channeluuid:)
- WWDC22 10117, Push to Talk:
  https://developer.apple.com/videos/play/wwdc2022/10117/
- Supported capabilities (iOS), by membership:
  https://developer.apple.com/help/account/reference/supported-capabilities-ios
- AudioRecordingIntent:
  https://developer.apple.com/documentation/appintents/audiorecordingintent
- AVCaptureEventInteraction:
  https://developer.apple.com/documentation/avkit/avcaptureeventinteraction
- Handling external player events:
  https://developer.apple.com/documentation/mediaplayer/handling-external-player-events-notifications
- `outputVolume`:
  https://developer.apple.com/documentation/avfaudio/avaudiosession/outputvolume
- `shouldMonitorBackgroundEvents`:
  https://developer.apple.com/documentation/gamecontroller/gccontroller/shouldmonitorbackgroundevents
- Configuring background execution modes:
  https://developer.apple.com/documentation/xcode/configuring-background-execution-modes
- Core Bluetooth background processing (archived guide):
  https://developer.apple.com/library/archive/documentation/NetworkingInternetWeb/Conceptual/CoreBluetooth_concepts/CoreBluetoothBackgroundProcessingForIOSApps/PerformingTasksWhileYourAppIsInTheBackground.html
- WWDC23 10233, AirPods press to mute:
  https://developer.apple.com/videos/play/wwdc2023/10233/
- AirPods camera remote: https://support.apple.com/guide/airpods/dev8e2a2ba2e
- HID volume keys routed into volume handling (forum answer):
  https://developer.apple.com/forums/thread/764062

Hardware and libraries:

- AB Shutter 3 key codes: https://dev.to/wincentbalin/key-codes-on-ab-shutter-3-2n0h
  and https://shkspr.mobi/blog/2016/02/cheap-bluetooth-buttons-and-linux/
- The iTag button characteristic: https://esphome.io/cookbook/ble_itag.html and
  https://thejeshgn.com/2017/06/20/reverse-engineering-itag-bluetooth-low-energy-button/
- Flic on a locked iPhone (reported): https://community.flic.io/post/18661 and
  https://community.flic.io/post/19908
- Flic and Shortcuts through TapShorts (reported): https://community.flic.io/post/22169
- The Flic app listing: https://apps.apple.com/us/app/flic-app/id977593793
- The Flic 2 iOS SDK: https://github.com/50ButtonsEach/flic2lib-ios and
  https://github.com/50ButtonsEach/flic2lib-ios/wiki/Tutorial
- Flic price in 2020: https://9to5mac.com/2020/12/02/flic-smart-home-buttons
- react-native-ble-plx: https://github.com/dotintent/react-native-ble-plx and
  https://www.npmjs.com/package/react-native-ble-plx
- XIAO ESP32-S3 Sense: https://www.seeedstudio.com/XIAO-ESP32S3-Sense-p-5639.html
- XIAO nRF52840 Sense:
  https://www.seeedstudio.com/Seeed-XIAO-BLE-Sense-nRF52840-p-5253.html
- Espressif audio codec:
  https://github.com/espressif/esp-adf-libs/blob/master/esp_audio_codec/README.md
- Espressif muxer:
  https://github.com/espressif/esp-adf-libs/blob/master/esp_muxer/README.md
- Omi (open-source wearable): https://github.com/BasedHardware/omi
