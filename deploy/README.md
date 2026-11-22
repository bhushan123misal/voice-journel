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

## Connect Claude (on the real server)

This needs the server from step 1.7, with DNS for `mcp.<domain>`.

1. On GitHub, create an OAuth App (Settings, Developer settings, OAuth Apps). Set the
   homepage to `https://mcp.<domain>` and the callback URL to exactly
   `https://mcp.<domain>/auth/callback`.
2. In `mcp.env` on the server, set `MCP_BASE_URL=https://mcp.<domain>`, the app's
   client ID and secret, my numeric GitHub user ID
   (`curl -s https://api.github.com/users/<login>` shows it as `"id"`), and two
   different random keys. Keep the keys: a new signing key makes Claude sign in again.
3. `docker compose up -d --build --wait`, then `./check.sh`.
4. In Claude, add a custom connector with the URL `https://mcp.<domain>/mcp`. Sign in:
   FastMCP's consent page comes first, then GitHub.
5. For Claude Code: `claude mcp add --transport http diary https://mcp.<domain>/mcp`,
   then `/mcp` to sign in.

Only the GitHub account with `ALLOWED_GITHUB_USER_ID` gets answers. Any other account
can finish the sign-in, but every request it sends is refused.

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
- The server itself (fixed IP, firewall, DNS, `DOMAIN`) is step 1.7 and still
  needs three decisions: AWS or a VPS, the domain, and how I log in.
