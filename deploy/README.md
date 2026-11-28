# Deploy

The server as containers, as in SPEC section 2.3:

| Container | Networks | Mounts | Reads |
|---|---|---|---|
| Caddy | app side, Claude side. Public ports 80 and 443 | its own two volumes | `caddy.env` |
| App API | app side only, with no way out to the internet | the data folder at `/data` | `api.env` |
| Worker | none at all | the data folder at `/data` | `worker.env` |
| MCP server | Claude side only | `/data/db` read-only, and its own volume at `/state` | `mcp.env` |

The Claude-side network has full internet for now. Limiting the MCP server to GitHub
and claude.ai is open question 10.10 in the spec.

## Files

- `compose.yaml`: the containers, networks and mounts.
- `Caddyfile`: routes `api.<domain>` to the API (bodies up to 25 MB) and the whole
  host `mcp.<domain>` to the MCP server.
- `api.env.example`, `worker.env.example`, `caddy.env.example`, `mcp.env.example`:
  copy each to the same name without `.example` and fill it in. The real env files
  are gitignored.
- `check.sh`: checks a running stack (see below).
- `server-setup.sh`: the one-time setup of a fresh Ubuntu 24.04 server.
- `lan.sh`, `compose.lan.yaml`, `Caddyfile.lan`: the laptop trial with the phone.
- `backup.sh`, `restore.sh`, `backup.env.example`: the nightly backup to Backblaze B2
  and the restore drill (see "Backups").
- `monitor.sh`: the checks behind the alert emails, run by
  `.github/workflows/monitor.yml` (see "Monitoring").

## Run it on the laptop

Needs Docker (OrbStack on the Mac).

```sh
cd deploy
cp caddy.env.example caddy.env     # DOMAIN=localhost
cp worker.env.example worker.env
(umask 077 && sed "s/^APP_TOKEN=.*/APP_TOKEN=$(openssl rand -hex 32)/" api.env.example > api.env)
(umask 077 && sed -e "s/^JWT_SIGNING_KEY=.*/JWT_SIGNING_KEY=$(openssl rand -hex 32)/" \
  -e "s/^STORAGE_ENCRYPTION_KEY=.*/STORAGE_ENCRYPTION_KEY=$(openssl rand -hex 32)/" \
  -e "s/^ALLOWED_GITHUB_USER_ID=.*/ALLOWED_GITHUB_USER_ID=1/" \
  -e "s/^GITHUB_CLIENT_ID=.*/GITHUB_CLIENT_ID=not-real/" \
  -e "s/^GITHUB_CLIENT_SECRET=.*/GITHUB_CLIENT_SECRET=not-real/" mcp.env.example > mcp.env)
mkdir -p data                      # the notes and the audio

docker compose up -d --build --wait   # the first build downloads both models, about 600 MB
./check.sh
```

On the laptop the MCP server starts with a placeholder GitHub app, so Claude cannot
sign in to it. Everything else works.

`check.sh` runs the end-to-end test from `server/scripts/e2e.sh` through Caddy over
HTTPS. It then checks that the worker has no network, that the API cannot reach the
internet, and that the MCP server asks for a sign-in, cannot write to `/data/db`,
sees no audio and cannot reach the API.

To send one of your own recordings through the containers:

```sh
docker compose exec -T caddy cat /data/caddy/pki/authorities/local/root.crt > /tmp/caddy-local.crt
cd ../server
BASE_URL=https://api.localhost/v1 CURL_CA_BUNDLE=/tmp/caddy-local.crt \
  APP_TOKEN="$(sed -n 's/^APP_TOKEN=//p' ../deploy/api.env)" \
  scripts/try.sh ~/Desktop/recording.m4a
```

Other commands, run from `deploy/`:

```sh
docker compose logs -f worker   # follow the worker's log
docker compose ps               # state and health of each container
docker compose restart caddy    # after changing the Caddyfile
docker compose down             # stop; the notes, audio, certificates and sign-ins stay
```

## Try it with the phone, on the laptop

`deploy/lan.sh` also serves the API at `https://<the Mac's Wi-Fi address>`, with Caddy's
own certificate, so the iPhone on the same Wi-Fi can use this laptop as its server
(`compose.lan.yaml` and `Caddyfile.lan`; never used on the server). `app/README.md`,
"Try it on the iPhone with the laptop as the server", has the steps.
`deploy/lan.sh off` puts Caddy back to normal.

## Set up the server

The lowest-cost setup chosen on 2026-11-23 (SPEC section 9): a Hetzner CAX11 for about
€6.50 a month, a free DuckDNS name, free B2 backups and free GitHub alert emails. Below,
`<name>` is my DuckDNS name and `<ip>` the server's IPv4 address.

1. **DuckDNS:** sign in at duckdns.org (with GitHub) and add a name. Every name under
   it, such as `api.<name>.duckdns.org`, points at the same address.
2. **Hetzner Cloud:** in a new project, add my SSH public key (`~/.ssh/id_ed25519.pub`;
   make one with `ssh-keygen -t ed25519` if there is none). Create a firewall named
   `diary` with inbound TCP 22, 80 and 443 only. Then create a server: type CAX11,
   image Ubuntu 24.04, IPv4 on, my SSH key, the `diary` firewall.
3. **DNS:** on duckdns.org, set the name's IP to `<ip>`. Check from the laptop:
   `dig +short api.<name>.duckdns.org` must print `<ip>`.
4. **Base setup**, from the repository on the laptop:

   ```sh
   scp deploy/server-setup.sh root@<ip>: && ssh root@<ip> bash server-setup.sh
   ```

   It installs Docker, sqlite3 and the AWS CLI, turns on security updates, and gives my
   key to the user with uid 1000 (`ubuntu`). Then it turns off root and password
   logins: from now on it is `ssh ubuntu@<ip>`, with `sudo` for admin work.
5. **The code:** the repository is private, so the server gets a read-only deploy key.
   On the server: `ssh-keygen -t ed25519 -N "" -f ~/.ssh/github`, then add
   `~/.ssh/github.pub` on GitHub under the repository's Settings, Deploy keys. Then:

   ```sh
   GIT_SSH_COMMAND="ssh -i ~/.ssh/github" git clone git@github.com:bhushan123misal/voice-journel.git
   cd voice-journel && git config core.sshCommand "ssh -i ~/.ssh/github"
   ```

6. **Env files**, in `voice-journel/deploy`, as for the laptop above, but with
   `DOMAIN=<name>.duckdns.org` in `caddy.env` and the real GitHub app in `mcp.env`
   ("Connect Claude" below). `mkdir -p data`, then:

   ```sh
   docker compose up -d --build --wait   # the first build takes a few minutes
   ./check.sh                            # end to end over real HTTPS
   ```

7. **Speed test (step 1.6):** send my test recordings from the laptop with
   `BASE_URL=https://api.<name>.duckdns.org/v1 APP_TOKEN=<token> server/scripts/try.sh <clip>`
   and note how long each takes; `docker stats` on the server shows the memory. If
   small.en is too slow, set `WHISPER_MODEL=base.en` in `worker.env` and
   `docker compose up -d`.
8. **The app:** in its Settings, the address `https://api.<name>.duckdns.org` and the
   `APP_TOKEN` from `api.env`.

To update the server later: `git pull && docker compose up -d --build --wait`.

## Connect Claude

1. On GitHub, create an OAuth App (Settings, Developer settings, OAuth Apps). Homepage
   `https://mcp.<name>.duckdns.org`, callback URL exactly
   `https://mcp.<name>.duckdns.org/auth/callback`.
2. In `mcp.env` on the server: `MCP_BASE_URL=https://mcp.<name>.duckdns.org`, the app's
   client ID and secret, my numeric GitHub user ID
   (`curl -s https://api.github.com/users/<login>` shows it as `"id"`), and two
   different random keys. Keep the keys: a new signing key makes Claude sign in again.
3. `docker compose up -d --wait`, then `./check.sh`.
4. In Claude, add a custom connector with the URL `https://mcp.<name>.duckdns.org/mcp`
   and sign in: FastMCP's consent page comes first, then GitHub. The free Claude plan
   allows one custom connector, which is enough.
5. For Claude Code: `claude mcp add --transport http diary https://mcp.<name>.duckdns.org/mcp`,
   then `/mcp` to sign in.

Only the GitHub account with `ALLOWED_GITHUB_USER_ID` gets answers. Any other account
can finish the sign-in, but every request it sends is refused.

## Backups

Nightly, `backup.sh` makes a sqlite3 `.backup` copy of `notes.db`, checks it, and
uploads it to `db/<date>/notes.db` in the B2 bucket. Then it syncs the audio folder to
`audio/`. It writes the result to `<data folder>/backup.status`, which `/healthz`
reports, so a failed backup reaches me by email (see "Monitoring").

1. In Backblaze B2, create a private bucket with encryption on and the lifecycle
   setting "keep all versions". Add no rule that deletes anything: whether audio is
   kept forever is still open (SPEC section 9).
2. Make a key for that bucket that can list and add files but not delete them. From
   the laptop, with the B2 command line tool:

   ```sh
   uvx b2 account authorize                      # with the account's master key
   uvx b2 key create --bucket <bucket> diary-backup listBuckets,listFiles,writeFiles
   ```

3. On the server, in `voice-journel/deploy`: `cp backup.env.example backup.env`,
   `chmod 600 backup.env`, and fill in the bucket, its S3 endpoint (on the bucket's page
   in B2) and the new key. Run `./backup.sh` once and check `cat data/backup.status`.
4. `crontab -e` as `ubuntu`, and add:

   ```
   30 3 * * * $HOME/voice-journel/deploy/backup.sh >> $HOME/backup.log 2>&1
   ```

   The script refuses to run as anyone but the owner of the data folder, so SQLite
   never leaves files the containers cannot write.
5. Restore drill, once, on the laptop, with a second key that can read
   (`uvx b2 key create --bucket <bucket> diary-restore listBuckets,listFiles,readFiles`):

   ```sh
   BACKUP_BUCKET=<bucket> BACKUP_ENDPOINT_URL=https://s3.<region>.backblazeb2.com \
     AWS_ACCESS_KEY_ID=<key id> AWS_SECRET_ACCESS_KEY=<key> \
     deploy/restore.sh /tmp/restored
   ```

   It rebuilds a data folder from the bucket alone and checks every note's audio file
   against its SHA-256. To switch a server to it: stop the stack, point `DATA_DIR` in
   `deploy/.env` at it, start the stack. `backup.sh` reads the same line, so the
   nightly backup follows.

`deploy/tests/backup-test.sh` runs both scripts against a fake S3 folder; the test
workflow runs it on every pull request. A note deleted on the server keeps its audio
and old database copies in the bucket, which is part of the open question about
keeping audio.

## Monitoring

`.github/workflows/monitor.yml` runs `monitor.sh` from GitHub every two hours. It reads
the public `/healthz` and fails, so GitHub emails me, when the server does not answer,
the database does not open, the worker's heartbeat is over 2 minutes old, a note has
waited over an hour, the last backup failed or is over 26 hours old, or the disk is
90% full.

1. On GitHub, in the repository's Settings, Secrets and variables, Actions, Variables:
   add `MONITOR_URL` = `https://api.<name>.duckdns.org/v1`. Until it exists, the job
   does nothing.
2. Run it once by hand: Actions, Monitor, Run workflow.
3. In my GitHub notification settings, under Actions, keep email on for failed runs.

Every two hours uses about 360 of the 2,000 free Actions minutes a month of a private
repository. To check by hand: `BASE_URL=https://api.<name>.duckdns.org/v1 deploy/monitor.sh`.

## Notes

- Upgrading a server that ran before Phase 2: create `mcp.env` first. Compose refuses
  to start any container while one of the env files is missing.
- The data folder is `deploy/data` unless `DATA_DIR` in `deploy/.env` says otherwise.
  It must exist before the stack starts, and the containers write to it as uid 1000.
- The MCP server can read the database only while the API runs, because the API
  keeps SQLite's `-wal` and `-shm` files in place. While the API is down, the tools
  answer "try again in a minute".
- Logs rotate at 10 MB, five files per container.
- On a stop, the worker has 60 seconds to finish the segment it is on.
- Hetzner does not encrypt the server's disk at rest. The backups in B2 are encrypted.
