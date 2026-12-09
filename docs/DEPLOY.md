# Deploying TailGuard at tailguard.gnfox.com

The product runs as **one process on port 19341**: FastAPI serves the API, the MCP-over-HTTP
surface and the built frontend. nginx terminates TLS and forwards to it. Two things in this
deployment are non-obvious and are why this file exists.

## 1. The SSE endpoints must not be buffered

The audit has a Server-Sent Events variant that replays the six pipeline steps as each one
lands. Under nginx's **default** buffering the browser receives nothing until the whole stream
has ended — the audit finishes at ~90 s and only then does every step appear at once. That
destroys the one thing the stream is for.

The template therefore has two dedicated locations with `proxy_buffering off`:

```nginx
location = /api/agent/audit/stream       { proxy_buffering off; proxy_cache off; proxy_read_timeout 600s; ... }
location = /api/agent/audit/demo/stream  { proxy_buffering off; proxy_cache off; proxy_read_timeout 120s; ... }
```

Both are **exact** (`location =`), so a query string cannot fall through to the buffered block.
The live stream gets 600 s because the public CoinGecko tier paces calls and the free RPC can
stall on a 429; the demo stream is sub-second and only needs 120 s as a safety net.

## 2. Egress in a datacenter is direct

`docker-compose.yml` sets `USE_PROXY_POOL=0`. There is no local proxy pool on a normal cloud
host, and a direct connection is the correct, faster path there. The multi-wave proxy racing
in `backend/app/services/proxy_http.py` exists for *this* dev machine, where every external
request is required to go through a pooled node; on the deployed host it is simply off.

## Bring-up

```bash
# on the host, from the repo root
docker compose up -d --build
curl -fsS http://127.0.0.1:19341/healthz     # {"ok":true,...}

# nginx + TLS
sudo cp deploy/nginx-tailguard.gnfox.com.conf /etc/nginx/conf.d/
sudo certbot --nginx -d tailguard.gnfox.com   # writes the :443 cert paths the template expects
sudo nginx -t && sudo systemctl reload nginx
```

Point the DNS `A`/`AAAA` record for `tailguard.gnfox.com` at the host before running certbot.

## Optional: a CoinGecko key

Without a key the app uses the public tier plus GeckoTerminal and paces calls at ~1.6 s; a full
live audit takes 30–90 s. A Demo or Pro key lifts the rate limit and drops this to seconds. Set
it through the environment and **never** commit it:

```bash
# deploy/.env  (git-ignored)
COINGECKO_DEMO_API_KEY=...
```

and uncomment the matching line in `docker-compose.yml`. `/healthz` reports the tier by name
only — never the key.

## Verifying the stream survived the proxy

```bash
# With buffering broken, the timestamps below would all be identical.
curl -N https://tailguard.gnfox.com/api/agent/audit/demo/stream \
  | while IFS= read -r line; do printf '%s  %s\n' "$(date +%T)" "${line:0:80}"; done
```

You should see `start`, then six `step` lines, then `report` arriving over the course of the
stream rather than in one burst at the end.

## Health and rollback

- `GET /healthz` → `{"ok": true, "coingecko_tier", "proxy_pool_enabled", "solana_rpc", "data_by"}`.
- The container has a healthcheck on `/healthz`; `docker compose ps` shows it.
- Rollback is `docker compose down` plus re-pointing to the previous image tag; the app keeps no
  local state, so a rollback loses nothing.
