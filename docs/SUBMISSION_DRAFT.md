# TailGuard — Submission Draft

**Superteam × CoinGecko Long Tail Hackathon · AI Agents track**

---

## One-line pitch

**TailGuard is the due-diligence agent that shows its receipts: it audits a Solana long-tail token across the chain and the market, prices the *exit* with a real round trip, and cites a hashed evidence record for every number — so a trader can see not just whether a token is risky, but whether the size they want to buy can be sold again at all.**

---

## The problem, in one paragraph

The long tail of Solana is where retail money goes to die. A token can have a live mint authority, a top-10 that owns most of the float, and a pool so thin that the only exit is a loss — and the tools that *list* these tokens say none of it. Worse, the "AI agents" that claim to score them hallucinate numbers that cannot be checked. The two failures compound: an unauditable score on top of a token that cannot be sold.

## The product

TailGuard is built around two ideas that most tools skip:

**1. Grounding is structural, not promised.** Every rule that fires carries at least one citation id, and the type system makes an uncited finding impossible to construct. Every fetch is hashed, and the digest, endpoint, timestamp, HTTP status and which API tier answered are all on the receipt. Click any `[E#]` and you see the raw response and the sha256 that proves it.

**2. The exit is priced, not assumed.** A buy quote tells you the entry price and nothing about whether you can get out. TailGuard quotes the round trip — SOL → token → SOL — at three sizes, using the tokens the buy actually produced. A token that buys fine and cannot be sold is the exact failure that ruins traders, and it is the one no buy-only tool catches. TailGuard reports it as a hard block, because there is no safe size.

## How CoinGecko is used (structural, not decorative)

TailGuard uses the CoinGecko API across **three tiers behind one interface** — pro, demo, and keyless — so the same six call shapes work for any operator. On the keyless tier it reaches the same pool, OHLCV and trade data through GeckoTerminal, and every receipt records which layer answered. Endpoints: `trending_pools`, `new_pools`, `pools/{addr}`, `pools/{addr}/ohlcv/hour`, `pools/{addr}/trades`, `search/pools`, `tokens/{mint}`, and `coins/solana/contract/{mint}` by contract. **Data by CoinGecko API** is shown on every data view and in every memo.

## How Solana is used

On-chain state via JSON-RPC: `getAccountInfo(jsonParsed)` for mint/freeze authority and Token-2022 extensions; `getTokenSupply`; `getTokenLargestAccounts` for top-1/5/10 concentration; `getTokenAccountsByOwner` for wallet holdings, asked once per token program so Token-2022 positions are not invisible. Exit pricing via Jupiter's quote API, round-trip.

## The four product surfaces, in two postures

Every view runs in one of two postures, switched from the top bar:

- **LIVE** (default) — every receipt is a real network fetch, stamped `LIVE`.
- **INSTANT DEMO** — every view is served from **labelled `SNAPSHOT` fixtures**, so the whole product is explorable in about a second on a locked-down network. The fixtures are *inputs only*: the verdicts are produced by the same `AgentEngine` running the same rules, so a demo audit cannot drift from a live one. Every panel and receipt says `SNAPSHOT`.

| Surface | What it proves |
| --- | --- |
| **Long-Tail Radar** | discovery that flags the dangerous shapes (thin, new, wash-suspect) before you click |
| **Agent Workbench** | the six-step audit running live over SSE, with the verdict, rules, exit stress, memo and evidence ledger; two one-click demos (audit the top flagged pool, or the exit-trap BLOCK) |
| **Wallet Risk Guard** | USD-weighted portfolio exposure — how much of what you hold is dangerous, not how many risky names you hold; a labelled five-holding demo shows all three verdicts and the roll-up math |
| **MCP Playground** | the same engine as five MCP tools any agent can call |

## The MCP angle (why this is an *agent*, not a dashboard)

The engine is a standalone MCP server (JSON-RPC over stdio; the playground calls the same tools over HTTP). Any MCP-capable agent — Claude Desktop, an IDE assistant, another orchestrator — can call `audit_solana_token_grounded`, get back a full grounded report, and reason over the receipts itself. Five tools: `scan_solana_longtail_radar`, `audit_solana_token_grounded`, `evaluate_trade_guard`, `audit_solana_wallet_risk`, and `audit_solana_demo_exit_trap` (the exit-trap case, sub-second, no network, marked `SNAPSHOT`). The web UI is one client; the agent surface is the product.

---

## Demo video — shot list (as rendered)

`docs/tailguard-demo-1080p.mp4` — 1920×1080, 30 fps, H.264/AAC, ~−16 LUFS, **154 s**. Every frame is captured from the real app in headless Chromium; the narration is synthesised over a pooled egress node. `docs/demo-qa.json` carries the measured length, geometry, loudness, true peak, black/silent spans and A/V skew; `docs/demo-audit-sheet.jpg` is a 4×3 contact sheet of the whole run. The renderer (`scripts/render_demo_video.py`) refuses to finish unless every QC gate passes.

**[0:00–0:30] The hook.**
Open on the Agent Workbench with the exit-trap BLOCK already on screen (labelled SNAPSHOT). *"This one has a live mint authority, eighty-two percent of supply in ten wallets, and a pool under ten thousand dollars… if I buy a thousand dollars, can I get back out? Here, the buy quote works and the sell quote fails. Verdict: block, maximum safe trade zero."*

**[0:30–0:59] The radar.**
Live CoinGecko pools, ranked by the ratios that precede a rug — volume over liquidity, pool age, one-hour drawdown. *"A token trading a hundred times its own liquidity is not healthy. It is suspect, and the radar prints that flag in the open."*

**[0:59–1:35] The six steps, live.**
A real audit of JUP runs over SSE: resolve, authority, holders, pool, exit stress, score. The pipeline fills in, then the APPROVE verdict and a click into the provenance drawer with the real sha256. *"Every number is tied to a receipt: the exact URL, the raw response, and a hash of those bytes."*

**[1:35–2:02] Grounding made visible.**
The report pans to the Rules panel and the grounding-coverage figure. *"When the public RPC refuses the holder query, the audit says unverified, and the coverage drops to match. It never fills the gap with a guess. Unverified is not safe."*

**[2:02–2:27] The wallet and the agent surface.**
Wallet Risk Guard's labelled five-holding portfolio: one USD-weighted risk score, all three verdicts per token. Then MCP Playground: invoke `audit_solana_demo_exit_trap`, show the returned JSON with `BLOCK_HIGH_RISK`, sub-second.

**[2:27–2:34] The close.**
*"Grounded long-tail due diligence, and a trade guard that is willing to say no. TailGuard. Data by CoinGecko API."*

---

## What is done, and what is honestly limited

**Done and verified:** six-step grounded audit; thirteen rules with the grounding invariant enforced in code and pinned by tests; the exit-trap detection; three-tier CoinGecko; Solana RPC with multi-endpoint rotation, per-endpoint cooldown and per-method block memory; multi-wave proxy racing; a shared fetch cache so a radar click reuses the same bytes and digest; Jupiter round-trip stress; wallet guard; MCP stdio server with five tools; four-view frontend with a LIVE / INSTANT DEMO posture switch and labelled SNAPSHOT fixtures for every view; **67 backend tests passing** plus a live smoke test against real JUP and BONK; `tsc` and `build` clean; headless end-to-end with zero console, page and API errors; a rendered and QC-gated demo video; a Docker + nginx deployment for `tailguard.gnfox.com`.

**Honestly limited:** the free public RPC frequently refuses `getTokenLargestAccounts`, so holder concentration is reported as unverified when that happens (and coverage drops to reflect it) — the client rotates endpoints and remembers the block rather than burning minutes re-proving it; without a CoinGecko key a full audit paces at ~30–120 s (the INSTANT DEMO posture exists so a reviewer need not wait, and is labelled SNAPSHOT); the exit stress reports the loss at three fixed sizes and does not model impact beyond Jupiter's route response; holder accounts are not identified as pool vaults vs wallets, so a large holder may be benign.

---

## Repo layout

- `backend/` — FastAPI app, engine, services, MCP server, tests
- `frontend/` — React + Vite, four views, provenance drawer
- `deploy/` — nginx SSE-safe reverse proxy; `docker-compose.yml` — single-service deploy on 19341
- `docs/screenshots/` — `01_radar.png` … `05_wallet_guard.png` (LIVE) and `06_block_verdict.png` (INSTANT DEMO)
- `docs/tailguard-demo-1080p.mp4`, `docs/demo-qa.json`, `docs/demo-audit-sheet.jpg` — the demo video and its QC
- `docs/DEPLOY.md` — how to bring up `tailguard.gnfox.com` (SSE buffering off, direct egress)
- `README.md` — full technical documentation
- `docs/SUBMISSION_DRAFT.md` — this document
