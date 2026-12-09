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

## The four product surfaces

| Surface | What it proves |
| --- | --- |
| **Long-Tail Radar** | discovery that flags the dangerous shapes (thin, new, wash-suspect) before you click |
| **Agent Workbench** | the six-step audit running live over SSE, with the verdict, rules, exit stress, memo and evidence ledger |
| **Wallet Risk Guard** | USD-weighted portfolio exposure — how much of what you hold is dangerous, not how many risky names you hold |
| **MCP Playground** | the same engine as four MCP tools any agent can call |

## The MCP angle (why this is an *agent*, not a dashboard)

The engine is a standalone MCP server. Any MCP-capable agent — Claude Desktop, an IDE assistant, another orchestrator — can call `audit_solana_token_grounded`, get back a full grounded report, and reason over the receipts itself. The web UI is one client; the agent surface is the product.

---

## 3-minute demo video — shot list

**[0:00–0:20] The hook.**
Open on the Agent Workbench with a BLOCK verdict already on screen. Read the line: *"This token will let you buy it and will not let you sell it. TailGuard found that by quoting the exit, not the entry."*

**[0:20–0:50] The radar.**
Switch to Long-Tail Radar. Point at two rows: one *wash-suspect* (24h volume 200× the reserve) and one *thin* (reserve under $10k). Click the *thin* row — the workbench opens and starts auditing it live.

**[0:50–1:40] The six steps, live.**
Watch the pipeline fill in: resolve, authority, holders, pool, exit stress, score. Narrate the interesting beats:
- *"Mint authority still live — that's a −25 and a hard block."*
- *"At $100 the round trip loses 8%; at $1,000 the sell quote fails entirely. There is no size that is safe."*
Click the red `[E#]` next to the exit-trap rule — the provenance drawer slides out with the failed sell quote, its HTTP status, and the sha256. *"Every number in that verdict is one click from the bytes it came from."*

**[1:40–2:10] Grounding made visible.**
Point at the grounding-coverage figure. Show it at 83% on a run where holder concentration could not be read, and open the **Limitations** panel: *"It doesn't guess when it can't check — it names the gap. 83% coverage means one dimension was unverifiable, not that the token is 83% safe."*

**[2:10–2:40] The wallet and the agent surface.**
Wallet Risk Guard: paste a wallet, show the USD-weighted risk score and the BLOCKed positions. Then MCP Playground: invoke `evaluate_trade_guard`, show the JSON answer with `approved`, `max_safe_trade_usd` and `limitations`.

**[2:40–3:00] The close.**
Back to the README line: *"TailGuard is the due-diligence agent that shows its receipts. Data by CoinGecko API. It never holds a key and never signs a trade — it tells you whether the exit exists before you take the entry."*

---

## What is done, and what is honestly limited

**Done and verified:** six-step grounded audit; twelve rules (thirteen codes) with the grounding invariant enforced in code and pinned by tests; the exit-trap detection; three-tier CoinGecko; Solana RPC with 429 backoff; Jupiter round-trip stress; wallet guard; MCP stdio server with four tools; four-view frontend; 34 backend tests passing plus a live smoke test against real JUP and BONK; `tsc` and `build` clean; headless end-to-end with zero console, page and API errors.

**Honestly limited:** the free public RPC frequently refuses `getTokenLargestAccounts`, so holder concentration is reported as unverified when that happens (and coverage drops to reflect it); without a CoinGecko key a full audit paces at ~30–90 s; the exit stress reports the loss at three fixed sizes and does not model impact beyond Jupiter's route response; holder accounts are not identified as pool vaults vs wallets, so a large holder may be benign.

---

## Repo layout

- `backend/` — FastAPI app, engine, services, MCP server, tests
- `frontend/` — React + Vite, four views, provenance drawer
- `docs/screenshots/` — `01_radar.png`, `02_agent_verdict.png`, `03_provenance_drawer.png`, `04_wallet_mcp.png`, `05_wallet_guard.png`
- `README.md` — full technical documentation
- `docs/SUBMISSION_DRAFT.md` — this document
