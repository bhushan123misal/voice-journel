# Voice diary

A personal voice diary. Hold a button on the iPhone, say what just happened, let go.
Every note is saved with its time, transcribed on my own server, and later Claude
tells me what I did today and what I still have to do.

> "I'm at the gym." · "Bench 45 kg for 3 reps." · "Called mom." · "Need to buy groceries tomorrow."
>
> **Me:** What did I do today?
> **Claude:** Gym in the morning (bench 45 kg × 3). Called mom after lunch. Still to do: groceries tomorrow.

## How it works

1. **Record:** an Expo iPhone app records a short clip and saves it on the phone first.
2. **Upload:** a queue sends clips one at a time and keeps retrying. The phone deletes its
   copy only after the server confirms it has the clip.
3. **Transcribe:** a faster-whisper worker on the server turns speech into text and adds it
   to a search index.
4. **Ask:** Claude connects through a read-only MCP connector, signed in with GitHub, and
   answers from the text of the notes.

It runs on one small Hetzner server (about €6.50 a month), with a free DuckDNS name,
free Backblaze B2 backups and free GitHub alert emails. `deploy/README.md` has the setup.

The app side writes and the Claude side only reads. They share nothing but the notes
database, and the Claude side never sees audio.

## Status

| Phase | What | Status |
|---|---|---|
| Design | Spec, architecture diagrams, implementation plan | Done |
| 1 | Server core: database, API, transcription worker | In progress. Steps 1.1 to 1.5 are merged (PRs #1 and #2): the server runs in containers behind Caddy. Left: the speed test (1.6) and the first deploy (1.7), which need an AWS account and the deploy decisions |
| 2 | Claude connection: MCP server, GitHub sign-in | Built and checked on the laptop. Signing in from Claude needs the real server and a GitHub OAuth App |
| 3 | Recording app, upload queue, backups | Built and tested without a phone. Needs a build on the iPhone, the B2 bucket and a field test |
| 4 | Notes in the app: list, play, edit, delete | Built with Phase 3. The check against Claude needs the phone |
| 5 | Daily-use polish | Retry, rate limits and the monitoring checks are built. The email sender (SPEC 10.1) and the vocabulary file (5.3) wait on decisions |

## Documents

- [`docs/SPEC.md`](docs/SPEC.md): the design and the source of truth.
- [`docs/architecture.md`](docs/architecture.md): system, write-path, read-path and lifecycle diagrams.
- [`docs/implementation-plan.md`](docs/implementation-plan.md): every phase, with steps and checks.
- [`CLAUDE.md`](CLAUDE.md): the rules the code must keep, which every review checks.

## Repository layout

```
docs/       spec, architecture diagrams, plans
server/     Python 3.12 server: shared core, App API, transcription worker,
            MCP server (see server/README.md)
deploy/     Docker Compose, Caddy and one env example per container
            (see deploy/README.md)
app/        Expo iPhone app (see app/README.md)
.github/    the test workflow and the Claude review workflow
```

## Tests and reviews

Every pull request runs the server's lint and fast tests, the backup test, and the
app's typecheck, lint and tests ([`.github/workflows/tests.yml`](.github/workflows/tests.yml)).

Every pull request is reviewed by Claude through GitHub Actions
([`.github/workflows/claude-code-review.yml`](.github/workflows/claude-code-review.yml)).
It comments on each line with a problem and finishes with one summary comment.
It needs the Claude GitHub App installed on the repository and one repository secret:
`CLAUDE_CODE_OAUTH_TOKEN` or `ANTHROPIC_API_KEY`.
