# Deploy

The server as containers, as in SPEC section 2.3. Phase 1 runs three of them:

| Container | Networks | Mounts | Reads |
|---|---|---|---|
| Caddy | app side, Claude side. Public ports 80 and 443 | its own two volumes | `caddy.env` |
| App API | app side only, with no way out to the internet | the data folder at `/data` | `api.env` |
| Worker | none at all | the data folder at `/data` | `worker.env` |

The MCP server joins in Phase 2, on the Claude-side network.

## Files

- `compose.yaml`: the containers, networks and mounts.
- `Caddyfile`: routes `api.<domain>` to the API and refuses bodies over 25 MB.
- `api.env.example`, `worker.env.example`, `caddy.env.example`: copy each to the
  same name without `.example` and fill it in. The real env files are gitignored.
- `check.sh`: checks a running stack (see below).

## Run it on the laptop

Needs Docker (OrbStack on the Mac).

```sh
cd deploy
cp caddy.env.example caddy.env     # DOMAIN=localhost
cp worker.env.example worker.env
(umask 077 && sed "s/^APP_TOKEN=.*/APP_TOKEN=$(openssl rand -hex 32)/" api.env.example > api.env)
mkdir -p data                      # the notes and the audio

docker compose up -d --build --wait   # the first build downloads both models, about 600 MB
./check.sh
```

`check.sh` runs the end-to-end test from `server/scripts/e2e.sh` through Caddy over
HTTPS. It then checks that the worker has no network and that the API cannot reach
the internet.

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
docker compose down             # stop; the notes, audio and certificates stay
```

## Notes

- The data folder is `deploy/data` unless `DATA_DIR` in `deploy/.env` says otherwise.
  It must exist before the stack starts, and the containers write to it as uid 1000.
- Logs rotate at 10 MB, five files per container.
- On a stop, the worker has 60 seconds to finish the segment it is on.
- The server itself (fixed IP, firewall, DNS, `DOMAIN`) is step 1.7 and still
  needs three decisions: AWS or a VPS, the domain, and how I log in.
