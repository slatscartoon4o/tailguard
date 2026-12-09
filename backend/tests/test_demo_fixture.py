"""
The instant-demo invariants.

The demo is the one place the product shows data that did not come off the wire, so it is also the
place where the grounding guarantees need the tightest tests. What these pin:

* the report is produced by the real engine, so the *exact* rule set fires (not a painted verdict);
* every receipt is stamped SNAPSHOT — a demo must never claim a live fetch;
* the exit trap is stated as a number ($0 safe size), not a colour;
* the grounding invariants still hold inside a fixture run: coverage 1.0, every rule cites a
  receipt that exists, the memo is fully cited;
* the demo wallet shows all three verdicts and rolls them up with production arithmetic;
* the HTTP and MCP surfaces serve the same report, flagged SNAPSHOT.
"""
from __future__ import annotations

import json

import pytest

from app.services.demo_fixture import (
    DEMO_MINT,
    DEMO_SYMBOL,
    DEMO_WALLET,
    JUP,
    RUGX,
    build_demo_report,
    demo_wallet_report,
)


# ---------------------------------------------------------------------------------------------
# The report itself
# ---------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def demo():
    return build_demo_report(1000.0, "balanced")


def test_demo_is_blocked_at_zero_safe_size(demo):
    assert demo.verdict == "BLOCK_HIGH_RISK"
    assert demo.score == 0.0
    assert demo.max_safe_trade_usd == 0.0


def test_demo_fires_the_five_intended_rules(demo):
    codes = {r.code for r in demo.rules}
    assert {"MINT_AUTHORITY_ACTIVE", "THIN_POOL_LIQUIDITY", "TOP10_HOLDER_CONCENTRATION",
            "WASH_VOLUME_ANOMALY", "JUPITER_EXIT_ROUTE_TRAP"} <= codes


def test_exit_trap_is_price_specific(demo):
    """$100 exits at 8.4%; $1,000 and $5,000 have no exit at all. That is the whole thesis."""
    by_size = {s.size_usd: s for s in demo.jupiter_stress}
    small = by_size[100.0]
    assert small.sell_ok is True
    assert small.round_trip_loss_pct == pytest.approx(8.4, abs=0.01)
    for size in (1_000.0, 5_000.0):
        assert by_size[size].buy_ok is True, f"${size:,.0f} buy should fill"
        assert by_size[size].sell_ok is False, f"${size:,.0f} sell should fail"


def test_every_receipt_is_snapshot(demo):
    assert demo.data_mode == "SNAPSHOT"
    assert len(demo.citations) == 12
    assert [c.id for c in demo.citations] == [f"E{i}" for i in range(1, 13)]
    assert {c.mode for c in demo.citations} == {"SNAPSHOT"}
    for c in demo.citations:
        assert c.sha256, f"{c.id} has no digest — a demo receipt still hashes its bytes"
        assert c.endpoint.startswith("snapshot://")


def test_grounding_invariants_hold_inside_a_fixture(demo):
    assert demo.grounding_coverage == 1.0
    known = {c.id for c in demo.citations}
    for r in demo.rules:
        assert r.citation_ids, f"{r.code} fired with no citation"
        assert set(r.citation_ids) <= known
    assert demo.limitations == [], "a fully-specified fixture has nothing unverified"


def test_memo_is_fully_cited_and_says_so(demo):
    memo = demo.memo_markdown
    assert "BLOCK_HIGH_RISK" in memo
    assert "Max safe trade: $0" in memo
    assert "EXIT FAILED" in memo
    assert "CoinGecko" in memo
    # Every rule line in the memo carries at least one [E#], so the prose is as grounded as the data.
    rule_lines = [ln for ln in memo.splitlines() if ln.startswith("- **")]
    assert rule_lines
    for ln in rule_lines:
        assert "[E" in ln, f"memo line cites nothing: {ln}"


def test_demo_does_not_need_the_network(demo):
    """If it touched the wire the run would be slow; a fixture audit is milliseconds of compute."""
    import time

    t0 = time.time()
    for _ in range(3):
        build_demo_report(1000.0, "balanced")
    assert (time.time() - t0) < 3.0


def test_demo_report_is_deterministic():
    """
    Two runs agree on everything except wall-clock-relative zeros.

    `pool_age_hours` is computed by the live reader against *now*, so it drifts by milliseconds
    between runs; that is the only field that may differ, and nothing else in the report can.
    """
    def _stable(rep):
        d = rep.model_dump(exclude={"generated_at_utc", "steps"})
        if d.get("pool"):
            d["pool"].pop("pool_age_hours", None)
        for c in d.get("citations") or []:
            if isinstance(c.get("raw_excerpt"), dict):
                c["raw_excerpt"].pop("pool_age_hours", None)
        return d

    a = build_demo_report(1000.0, "balanced")
    b = build_demo_report(1000.0, "balanced")
    assert _stable(a) == _stable(b)


def test_profile_numbers_are_internally_consistent():
    """The price, the pool reserve and the quote all have to tell the same story."""
    assert RUGX.price_usd > 0
    assert RUGX.trips[1000.0] == (True, False, None), "the trap is sell-side at $1,000"
    assert RUGX.volume_24h_usd / RUGX.reserve_usd > 25, "wash rule needs turnover over 25x"
    assert RUGX.age_hours > 24, "age rule must stay quiet"
    assert JUP.trips[5000.0][0] and JUP.trips[5000.0][1], "the clean profile exits at every size"


# ---------------------------------------------------------------------------------------------
# The wallet demo
# ---------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def wallet():
    return demo_wallet_report()


def test_wallet_shows_all_three_verdicts(wallet):
    verdicts = {t.verdict for t in wallet.tokens if t.verdict}
    assert verdicts == {"APPROVE", "CAUTION_REDUCE_SIZE", "BLOCK_HIGH_RISK"}


def test_wallet_is_snapshot_end_to_end(wallet):
    assert wallet.data_mode == "SNAPSHOT"
    assert wallet.citations
    assert {c.mode for c in wallet.citations} == {"SNAPSHOT"}
    assert wallet.wallet_address == DEMO_WALLET


def test_wallet_weights_by_usd(wallet):
    """The roll-up is a USD-weighted mean, not a count of red rows."""
    assert wallet.portfolio_risk_score is not None
    assert 0 < wallet.portfolio_risk_score < 100
    # RUGX is 0 and is the largest position; the score must be dragged well below 50.
    assert wallet.portfolio_risk_score < 50


def test_wallet_bluechips_priced_but_not_audited(wallet):
    blue = [t for t in wallet.tokens if t.symbol in {"SOL", "USDC"}]
    assert len(blue) == 2
    for t in blue:
        assert t.audit_score is None and t.verdict is None


# ---------------------------------------------------------------------------------------------
# The HTTP and MCP surfaces
# ---------------------------------------------------------------------------------------------


def test_demo_presets_descriptor():
    from fastapi.testclient import TestClient

    from app.main import app

    body = TestClient(app).get("/api/presets").json()
    assert body["demo"]["mint"] == DEMO_MINT
    assert body["demo"]["symbol"] == DEMO_SYMBOL
    assert body["demo"]["data_mode"] == "SNAPSHOT"


def test_demo_http_route_serves_a_snapshot_block():
    from fastapi.testclient import TestClient

    from app.main import app

    rep = TestClient(app).get("/api/agent/audit/demo?trade_size_usd=1000").json()
    assert rep["verdict"] == "BLOCK_HIGH_RISK"
    assert rep["data_mode"] == "SNAPSHOT"
    assert rep["grounding_coverage"] == 1.0
    assert all(c["mode"] == "SNAPSHOT" for c in rep["citations"])


def test_demo_sse_replays_six_steps_then_the_report():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app).stream("GET", "/api/agent/audit/demo/stream?trade_size_usd=1000") as resp:
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")
        events: list[tuple[str, dict]] = []
        cur = None
        for raw in resp.iter_lines():
            line = raw.strip() if isinstance(raw, str) else raw.decode().strip()
            if not line:
                continue
            if line.startswith("event:"):
                cur = line.split(":", 1)[1].strip()
            elif line.startswith("data:") and cur:
                events.append((cur, json.loads(line.split(":", 1)[1].strip())))
    kinds = [e[0] for e in events]
    assert kinds[0] == "start"
    assert kinds[-1] == "report"
    assert {d["index"] for k, d in events if k == "step"} == {1, 2, 3, 4, 5, 6}
    assert events[-1][1]["data_mode"] == "SNAPSHOT"


def test_demo_wallet_http_route():
    from fastapi.testclient import TestClient

    from app.main import app

    rep = TestClient(app).get("/api/wallet/audit/demo").json()
    assert rep["data_mode"] == "SNAPSHOT"
    assert rep["tokens_scanned"] == 5


def test_demo_mcp_tool():
    from app import mcp_server

    resp = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                              "params": {"name": "audit_solana_demo_exit_trap",
                                         "arguments": {"trade_size_usd": 1000}}})
    assert resp["result"]["isError"] is False
    payload = json.loads(resp["result"]["content"][0]["text"])
    assert payload["data_mode"] == "SNAPSHOT"
    assert payload["report"]["verdict"] == "BLOCK_HIGH_RISK"
