# Architecture

These diagrams draw the design in [`SPEC.md`](SPEC.md). If a diagram disagrees with
the spec, the spec wins.

How to read them:

- **Blue** lines and boxes are the app side (the write path). **Purple** ones are the
  Claude side (the read path).
- A dashed line, or a box marked "later", is Phase 6 work that does not exist yet.
- `<domain>` is a placeholder until the domain name is chosen.
- The sign-in hops appear only in diagram 3: my browser, and the MCP server reading
  Claude's client details from claude.ai.
- Not drawn, because the spec does not describe them yet: where Caddy gets its
  certificates, how I log in to the server, and what sends monitoring emails.

## 1. System architecture

```mermaid
flowchart TB
  BT["Bluetooth recorder (later)"]

  subgraph PHONE["iPhone"]
    REC["Push-to-talk recorder"]
    APP["iOS app"]
    QUEUE[("Upload queue")]
  end

  subgraph CLOUD["Anthropic's cloud"]
    CLAUDE["Claude (web, desktop, mobile)"]
  end

  subgraph LAPTOP["My laptop"]
    CC["Claude Code"]
  end

  subgraph SERVER["My server"]
    CADDY["Caddy :80 / :443"]
    subgraph NETA["Docker network: app side"]
      API["App API :8000"]
    end
    subgraph NETM["Docker network: Claude side"]
      MCP["MCP server :8001"]
    end
    WORKER["Transcription worker (no network)"]
    subgraph VOL["Data volume /data"]
      HB["worker.heartbeat"]
      AUDIO[("audio files")]
      DB[("notes.db")]
    end
    BACKUP["Nightly backup (cron)"]
  end

  subgraph EXT["External services"]
    S3[("B2 bucket")]
    GH["GitHub"]
  end

  REC --> APP
  APP --- QUEUE
  BT -. "later" .-> APP
  APP -- "HTTPS · APP_TOKEN" --> CADDY
  CADDY -- "HTTP · host api.#lt;domain#gt;" --> API
  API -- "reads, writes" --> AUDIO
  API -- "reads, writes" --> DB
  WORKER -- "reads" --> AUDIO
  WORKER -- "reads, writes" --> DB
  WORKER -- "writes" --> HB
  CLAUDE -- "HTTPS · OAuth token" --> CADDY
  CC -- "HTTPS · OAuth or static token" --> CADDY
  CADDY -- "HTTP · host mcp.#lt;domain#gt;" --> MCP
  MCP -- "read-only" --> DB
  MCP -- "HTTPS · client ID and secret" --> GH
  DB -- "copy" --> BACKUP
  AUDIO -- "copy" --> BACKUP
  BACKUP -- "HTTPS · list-and-write B2 key" --> S3

  classDef appSide stroke:#1f6feb,stroke-width:2px
  classDef claudeSide stroke:#8250df,stroke-width:2px
  class REC,APP,QUEUE,API,WORKER appSide
  class CLAUDE,CC,MCP,GH claudeSide
  linkStyle 3,4,5,6,7,8,9 stroke:#1f6feb,stroke-width:2px
  linkStyle 10,11,12,13,14 stroke:#8250df,stroke-width:2px
```

Both sides enter through Caddy, which only routes by host name, and after that they
meet in one place: `notes.db` in the data volume, which the MCP server can read but
not write. The worker has no network and touches only the volume, and the MCP server
cannot see the audio files at all.

## 2. Write path

```mermaid
sequenceDiagram
  autonumber
  actor Me
  box iPhone
    participant App as iOS app
  end
  box My server
    participant API as App API
    participant Vol as Data volume
    participant W as Worker
  end

  Me->>App: Hold, speak, release
  Note over App: Save clip, add queue row
  App->>API: POST /v1/notes (HTTPS, APP_TOKEN)
  API->>Vol: Store audio, insert note (pending)
  API--xApp: 201 Created (reply lost)
  Note over App: Wait 5 s, then retry
  App->>API: POST /v1/notes (same id, same bytes)
  API->>Vol: Find same id and hash
  API-->>App: 200 already stored
  Note over App: Delete local clip
  W->>Vol: Claim oldest pending (transcribing)
  Vol-->>W: Audio file
  Note over W: Transcribe
  W->>Vol: One transaction: transcript, done, index
  Note over Vol: Note is now searchable
```

The app deletes its copy of a clip only after the server confirms it, so the lost
reply in step 4 leads to a retry, and the retry gets 200 because the same id and bytes
are already stored. Had the first attempt never reached the server, the retry would
get 201 instead; either way the note is searchable once the worker's transaction in
step 10 commits.

## 3. Read path

```mermaid
sequenceDiagram
  autonumber
  actor Me
  participant B as My browser
  box Anthropic's cloud
    participant C as Claude
  end
  box My server
    participant M as MCP server
    participant DB as notes.db
  end
  participant G as GitHub

  opt First use only: connector sign-in
    C->>M: POST /mcp (no token)
    M-->>C: 401 + WWW-Authenticate
    C->>M: Read OAuth metadata
    C->>B: Open sign-in page
    B->>M: GET /authorize (PKCE S256)
    M->>C: Fetch Claude's client details
    M-->>B: Consent page
    B->>M: I approve
    M-->>B: Redirect to GitHub
    B->>G: Sign in
    G-->>B: Redirect to /auth/callback
    B->>M: GET /auth/callback (GitHub code)
    M->>G: Exchange code (client ID, secret)
    M-->>B: Redirect to Claude's callback
    B->>C: Deliver MCP server's code
    C->>M: POST /token (code, PKCE verifier)
    M-->>C: Token signed by MCP server
  end

  Me->>C: "What did I do today?"
  C->>M: Call list_notes (HTTPS, OAuth token)
  M->>G: Confirm account behind token
  Note over M: Check ALLOWED_GITHUB_USER_ID
  M->>DB: Read-only query
  DB-->>M: Finished notes
  M-->>C: Note text (max 30,000 chars)
  C-->>Me: Answer
```

Steps 1 to 17 happen once, when I add the connector: I approve Claude on the MCP
server's consent page and sign in at GitHub, and Claude receives a token issued by
the MCP server, never GitHub's own. After that, every question is steps 18 to 24:
the MCP server serves the call only if the token belongs to my GitHub user ID, and
it returns text read from `notes.db`, never audio.

## 4. Note lifecycle

```mermaid
stateDiagram-v2
  direction LR
  [*] --> exists: upload stored
  state "Note exists" as exists {
    direction LR
    [*] --> pending
    pending --> transcribing: worker claims (+1 attempt)
    transcribing --> done: transcript saved
    transcribing --> pending: error or worker restart (attempt 1 or 2)
    transcribing --> failed: error or worker restart (attempt 3)
    failed --> pending: retry (attempts back to 0)
    done --> done: edit
  }
  exists --> [*]: delete (any state)
```

An attempt is counted when the worker claims a note, so a crash counts like an error:
when the worker starts again, a note left in transcribing goes back to pending, or to
failed if that was its third attempt. Retry is the only way out of failed, edits are
possible only in done, and a note can be deleted in any state.
