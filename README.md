# TailGuard

**Grounded due-diligence and trade-guard for Solana long-tail tokens — an AI agent that shows its receipts.**

> Data by [CoinGecko API](https://www.coingecko.com/en/api). On-chain state via Solana JSON-RPC. Exit pricing via Jupiter.

Long-tail Solana tokens are where a retail trader's money disappears: a fresh mint with live authority, a pool thin enough that the exit does not exist at the size you bought, a top-10 that owns the float. The tools that surface these tokens list them enthusiastically and say nothing about whether they can be sold.

TailGuard is the opposite. It takes a mint, runs six investigative steps against real sources, and returns a verdict in which **every number cites a hashed evidence receipt you can re-check by hand**. When it cannot verify something, it says so and states what is missing — it never fills the gap with an estimate.

```
Verdict: BLOCK_HIGH_RISK · score 20/100 · coverage 100%
  ✗ MINT_AUTHORITY_ACTIVE  (−25)  the mint can still print supply [E3]
  ✗ JUPITER_EXIT_ROUTE_TRAP (−40) a sell quote failed at $1,000 — the position could not be exited [E11]
  ✗ THIN_POOL_LIQUIDITY     (−20) the primary pool holds $8,200 [E5]
Max safe trade: $0
```

---

## What it does

| View | Path | What it answers |
| --- | --- | --- |
| **Long-Tail Radar** | `/` → Radar | What is moving or newly minted, and which pools carry a flag (thin, new, wash-suspect) |
| **Agent Workbench** | `/` → Workbench | Is *this* token safe to hold, and is *this size* safe to trade — with the six-step pipeline visible as it runs |
| **Wallet Risk Guard** | `/` → Wallet | How much of what this wallet holds is dangerous, weighted by USD exposure |
| **MCP Playground** | `/` → MCP | The same engine as five MCP tools any agent can call |

The whole app has two postures, switched from the top bar:

- **LIVE** (default) — every view hits the wire; every receipt is a real fetch stamped `LIVE`.
- **INSTANT DEMO** — every view is served from **labelled `SNAPSHOT` fixtures**, so the entire product is explorable in about a second on a locked-down network. Every panel and every receipt says `SNAPSHOT`: nothing pretends to be a live fetch. The fixtures are inputs only — the reasoning that produces the verdict is the real `AgentEngine` running the real rules, so a demo audit cannot drift from a live one.

The engine is also a **standalone MCP server** (`backend/app/mcp_server.py`, JSON-RPC over stdio) exposing:

- `scan_solana_longtail_radar`
- `audit_solana_token_grounded`
- `evaluate_trade_guard`
- `audit_solana_wallet_risk`
- `audit_solana_demo_exit_trap` — the exit-trap case, sub-second, no network (marked `SNAPSHOT`)

---

## The six-step audit

Each step is what a careful human does, in order, and each emits evidence the moment it settles:

1. **Resolve** the mint and its deepest pool (GeckoTerminal → CoinGecko contract lookup)
2. **Authority** — `getAccountInfo(jsonParsed)`: is `mintAuthority` / `freezeAuthority` live? Is it Token-2022, and does it carry `permanentDelegate`, `nonTransferable` or a transfer fee?
3. **Holders** — supply and `getTokenLargestAccounts` concentration (top-1 / 5 / 10)
4. **Pool** — reserve, 24h volume, age, buys/sells, and hourly OHLCV
5. **Exit stress** — Jupiter **round trip** at $100 / $1,000 / $5,000: SOL → token → SOL, pricing the exit with the exact tokens the buy produced
6. **Score** — apply the rules, decide the verdict, write the memo

### Why the round trip, and not a quote

A buy quote tells you the entry price and nothing about the exit. TailGuard quotes the *round trip*: it buys with SOL, then sells the tokens it actually received, and reports the loss. A token that quotes fine on the way in and **fails on the way out** is the exact case that ruins a trader, and it is invisible to any tool that only quotes buys. That failure is the `JUPITER_EXIT_ROUTE_TRAP` rule — a hard block, because there is no size at which the position is safe.

---

## The thirteen rules and the grounding invariant

Every rule that fires carries **at least one citation id**. This is not a convention — it is enforced by the type system and re-asserted before a report leaves:

```python
class RuleFinding(BaseModel):
    citation_ids: list[str] = Field(min_length=1)  # a finding with no evidence cannot be constructed
```

and the engine raises if any rule cites an id not in the ledger. So "grounded" is a property of the code, not a promise in this README.

| Rule | Severity | Penalty | Fires when |
| --- | --- | --- | --- |
| `MINT_AUTHORITY_ACTIVE` | critical | 25 | the mint can still print supply — **blocks** |
| `FREEZE_AUTHORITY_ACTIVE` | high | 20 | the freeze authority can block your accounts |
| `TOKEN2022_HIGH_RISK_EXT` | critical | 25 | permanent delegate / non-transferable / transfer fee — **blocks** |
| `TOP1_HOLDER_CONCENTRATION` | high | 15 | one account > 20% of supply |
| `TOP10_HOLDER_CONCENTRATION` | medium/high | 10/20 | top-10 > 40% / > 65% |
| `THIN_POOL_LIQUIDITY` | high/critical | 12/20 | reserve < $50k / < $10k |
| `ULTRA_NEW_POOL_AGE` | medium/high | 6/12 | pool < 24h / < 2h old |
| `WASH_VOLUME_ANOMALY` | high | 12 | 24h volume > 25× the reserve |
| `TRADE_ORDERFLOW_SKEW` | medium | 8 | > 72% of recent trades are sells |
| `OHLCV_INTRADAY_DRAWDOWN` | high | 10 | the hourly close is > 40% below the window high |
| `JUPITER_EXIT_ROUTE_TRAP` | critical | 40 | a sell quote fails at a tested size — **blocks** |
| `JUPITER_ROUND_TRIP_LOSS` | high | 12 | round-trip loss exceeds the profile tolerance |
| `POSITION_TO_LIQUIDITY_RATIO` | high | 10 | the requested size is too large a share of the pool |

(Thirteen codes; the top-1/top-5/top-10, liquidity and age rules each span two tiers, and the strictest that applies fires.)

### `grounding_coverage`

The fraction of the six checked dimensions that rest on a hashed receipt. A dimension whose data **could not be fetched counts as a gap**, so a half-blind audit honestly reports below 1.0 rather than a clean-looking number. The tests pin a fully-live audit at exactly 1.0.

### Limitations, stated

When a source will not answer, the report lists it under **Limitations** and the memo says *unverified*, which is a different and more honest statement than *safe*. You will see this in practice: the free public Solana RPC intermittently refuses `getTokenLargestAccounts`, so holder concentration comes back unverified and coverage reads 83%, not 100% — with the gap named, not hidden.

---

## The evidence ledger

Every fetch goes through one transport (`backend/app/services/proxy_http.py`) that hashes the raw bytes. A receipt is:

```json
{
  "id": "E1",
  "endpoint": "https://api.geckoterminal.com/api/v2/networks/solana/tokens/JUP…",
  "layer": "geckoterminal",
  "fetched_at_utc": "2026-12-09T07:28:52Z",
  "http_status": 200,
  "sha256": "41b5b6f8a6143dc3cc46d10d7bf640b1b593618fefa24b763ae810bf7a0787ed",
  "bytes": 934,
  "latency_ms": 878,
  "via_proxy": true,
  "detail": "token identity and price",
  "raw_excerpt": { "symbol": "JUP", "name": "Jupiter" }
}
```

Click any `[E#]` in the UI and the drawer shows all of it. Re-fetch the endpoint, hash the bytes, and you have checked the figure yourself.

---

## CoinGecko API usage (three tiers, one interface)

The same six call shapes work whether the operator has a Pro key, a Demo key, or nothing at all:

| Tier | Base | Auth |
| --- | --- | --- |
| `coingecko-pro` | `https://pro-api.coingecko.com/api/v3` | `x-cg-pro-api-key` |
| `coingecko-demo` | `https://api.coingecko.com/api/v3` | `x-cg-demo-api-key` |
| `coingecko-public` | `https://api.coingecko.com/api/v3` | none |
| `geckoterminal` | `https://api.geckoterminal.com/api/v2` | none |

`/onchain/...` exists only on pro/demo; the public tier reaches the same pools, OHLCV and trades through GeckoTerminal, which is the same data underneath. Every number records **which layer answered** in its receipt. Endpoints used: `trending_pools`, `new_pools`, `pools/{addr}`, `pools/{addr}/ohlcv/hour`, `pools/{addr}/trades`, `search/pools`, `tokens/{mint}`, `coins/solana/contract/{mint}`, `simple/price`.

---

## Solana integration

- `getAccountInfo(jsonParsed)` → mint/freeze authority, decimals, supply, Token-2022 extensions
- `getTokenSupply` → supply (used only if `getAccountInfo` did not already return it)
- `getTokenLargestAccounts` → top-1/5/10 concentration
- `getTokenAccountsByOwner` → wallet holdings, asked once per token program (classic **and** Token-2022, so Token-2022 positions are not invisible)

The public RPC is rate-limited and answers 429 freely, so every call goes through a small budget with geometric backoff. A refused call is recorded as *unavailable* — never retried into the ground, never substituted with an estimate.

TailGuard never holds a private key and never signs a transaction. It reads public chain state and quotes prices; the trade, if any, is the user's to make and sign in their own wallet.

---

## Run it

### Backend (port 19341)

```bash
cd backend
pip install -r requirements.txt
python -m app.main                 # http://127.0.0.1:19341
```

### Frontend

```bash
cd frontend
npm install
npm run dev                        # http://127.0.0.1:19342, proxying /api to :19341
npm run build                      # emits dist/, which the backend serves at /
```

### MCP server

```bash
cd backend
python -m app.mcp_server           # JSON-RPC over stdio
python -m app.mcp_server --selftest
```

### Configuration

All optional; every value has a working default. See `.env.example`.

| Variable | Default | Meaning |
| --- | --- | --- |
| `COINGECKO_PRO_API_KEY` | — | enables the pro tier |
| `COINGECKO_DEMO_API_KEY` | — | enables the demo tier |
| `PROXY_POOL_URL` | local proxy pool | where to source healthy egress nodes |
| `USE_PROXY_POOL` | `1` | set `0` for a direct-egress deployment |
| `PROXY_RACE_NODES` | `6` | nodes asked concurrently per fetch |
| `PROXY_RACE_WAVES` | `3` | fresh waves raced before a fetch reports failure |
| `SOLANA_RPC_URL` | public mainnet | primary RPC endpoint |
| `SOLANA_RPC_FALLBACK_URLS` | 3 public RPCs | comma-separated backups; the client rotates and remembers cooldowns |
| `JUPITER_QUOTE_URL` | `lite-api.jup.ag` | quote endpoint |
| `PORT` | `19341` | backend port |
| `CACHE_TTL_S` | `60` | shared response cache (radar → audit reuses the same bytes and digest) |

**No key is ever hard-coded, logged, or written to the ledger.** `/healthz` reports the tier by name only.

### Deployment

`docker-compose.yml` runs the whole app as one service on `19341` (set `USE_PROXY_POOL=0` for a host with direct egress). `deploy/nginx-tailguard.gnfox.com.conf` is a reverse-proxy template for `tailguard.gnfox.com` that turns off buffering on both SSE endpoints — without `proxy_buffering off` the six-step stream arrives as one lump after the audit finishes instead of step by step.

See `docs/DEPLOY.md` for the exact bring-up.

---

## Tests

```bash
cd backend
pytest -q                          # 67 pass, 4 skipped; the live network tests are skipped
TAILGUARD_LIVE=1 pytest -v tests/test_live_smoke.py   # real Solana tokens end to end
```

The suite covers all thirteen rules (each fires on a purpose-built payload), the verdict boundaries, the exit trap, the profile strictness ordering, the grounding invariant (fully-live ⇒ coverage 1.0), the API and SSE contracts, the MCP stdio protocol, the labelled demo fixtures (their verdicts, their determinism, and that every one of their receipts is stamped `SNAPSHOT`), RPC endpoint rotation and its cooldown/block memory, multi-wave proxy racing, the shared fetch cache, and a live smoke test against real JUP and BONK.

```bash
cd frontend
npx tsc --noEmit                   # zero errors
npm run build                      # zero errors
```

The end-to-end run (`scripts/e2e_shots.py`) drives the built app in headless Chromium — **no window focus, no physical input** — and fails if there is any console error, page error, or failed API request. It writes six submission screenshots to `docs/screenshots/`: `01_radar.png` through `05_wallet_guard.png` from the LIVE posture, and `06_block_verdict.png` from the labelled INSTANT DEMO, because the exit-trap BLOCK is the product's sharpest statement and it should be provable in under two seconds on any machine.

### The demo video

`scripts/render_demo_video.py` produces `docs/tailguard-demo-1080p.mp4` (1920×1080, 30 fps, H.264/AAC, ~−16 LUFS) together with `docs/demo-qa.json` (the measured length, geometry, loudness, true peak, black/silent spans and A/V skew) and `docs/demo-audit-sheet.jpg` (a 4×3 contact sheet of the whole run). Every frame is captured from the real app in headless Chromium; the narration is synthesised over a pooled egress node. The script refuses to finish unless every QC gate passes.

`scripts/reassemble_demo.py` rebuilds the same film from an existing capture under `.work/` — seconds instead of minutes — for when only an encoder or subtitle setting changed, and re-runs the same gates.

| Shot | Path |
| --- | --- |
| Live radar | `docs/screenshots/01_radar.png` |
| Live audit verdict | `docs/screenshots/02_agent_verdict.png` |
| Provenance drawer | `docs/screenshots/03_provenance_drawer.png` |
| MCP playground | `docs/screenshots/04_wallet_mcp.png` |
| Wallet risk guard | `docs/screenshots/05_wallet_guard.png` |
| Exit-trap BLOCK (INSTANT DEMO) | `docs/screenshots/06_block_verdict.png` |

---

## Architecture

```
backend/app/
  config.py            environment → frozen Settings; describe() exposes no secrets
  models.py            the typed contract; RuleFinding cannot exist without a citation
  services/
    proxy_http.py      the one egress: hashing, multi-wave node racing, caching, loopback exemption
    coingecko.py       three tiers behind one interface + payload readers for both shapes
    solana_rpc.py      on-chain reads: endpoint rotation, cooldown memory, 429-aware budget
    jupiter.py         round-trip exit stress
    agent_engine.py    the six steps, the rules, the ledger, the memo, the SSE stream
    wallet_guard.py    wallet holdings → USD-weighted portfolio risk
    demo_fixture.py    labelled SNAPSHOT fixtures for the instant demo (inputs only, real engine)
    snapshots.py       calibrated snapshot fallback, always labelled SNAPSHOT
  mcp_server.py        JSON-RPC over stdio, five tools
  main.py              FastAPI: API + SSE + static frontend
frontend/src/
  App.tsx  api.ts  types.ts  styles.css
  components/  RadarView · AgentWorkbench · WalletGuardView · McpPlayground · ProvenanceDrawer · ui
deploy/
  nginx-tailguard.gnfox.com.conf   SSE-safe reverse proxy for tailguard.gnfox.com
docker-compose.yml                 single-service deployment on port 19341
```

---

## Honest limitations

- **Hero-quote latency vs size.** The exit stress runs at three notional sizes and reports the loss at each; it does not model price impact beyond what Jupiter's route returns, so a very large trade's true cost can exceed the quoted round-trip loss.
- **Public-tier pacing.** Without a CoinGecko key the audit paces calls at ~1.6 s and a full run takes 30–120 s. A key drops this to seconds. The INSTANT DEMO posture exists precisely so a reviewer need not wait: it is labelled `SNAPSHOT` and runs the real engine on fixed inputs.
- **RPC availability.** `getTokenLargestAccounts` is frequently refused on the free public endpoint (measured 2026-12-09: 429 on every pooled node, 403/429/521 on five public RPCs). TailGuard rotates endpoints, remembers the cooldown, and after one short attempt reports concentration as *unverified* and drops coverage — rather than estimating it or burning minutes re-proving the refusal.
- **Holder identity.** `getTokenLargestAccounts` does not say whether an account is a pool vault or a burn address, so a large holder may be benign. The rule says so.
- **No execution.** TailGuard never signs or sends a trade.

---

*Built for the Superteam × CoinGecko Long Tail Hackathon, AI Agents track. Data by CoinGecko API.*
