"""
The rules, pinned.

Two kinds of test live here:

* **Contract tests** that inject fake clients and assert exact rule behaviour — these are the ones
  that would catch a real regression (a rule that stopped firing, a penalty that changed, a
  verdict boundary that moved).
* **The grounding invariant**, which is the product's headline claim: on a fully-live audit
  `grounding_coverage == 1.0`, and a rule can never fire without a citation. If either breaks the
  whole thesis breaks, so it is asserted hard.

The fakes return real-shaped payloads, so a change to the readers in `coingecko.py` is also
exercised here rather than only in the live smoke test.
"""
from __future__ import annotations

import json

import pytest

from app.services.agent_engine import PROFILES, AgentEngine, EvidenceLedger
from app.services.coingecko import TierAnswer
from app.services.proxy_http import HttpResult

MINT = "TestMint111111111111111111111111111111111111"
POOL = "TestPool111111111111111111111111111111111111"


# ---------------------------------------------------------------------------------------------
# Fake transport pieces
# ---------------------------------------------------------------------------------------------


def _http(body: dict, status: int = 200) -> HttpResult:
    raw = json.dumps(body).encode()
    return HttpResult(url="https://fake/endpoint", ok=status == 200, status=status, body=raw, latency_ms=5)


def _answer(body: dict, layer: str = "geckoterminal") -> TierAnswer:
    return TierAnswer(layer=layer, result=_http(body))


class FakeCg:
    """A CoinGecko stand-in whose every response is exactly what the test wants to score."""

    def __init__(self, *, symbol="TEST", price=0.01, reserve=1_000_000, vol=100_000,
                 age_hours=500.0, token_ok=True, ohlcv=None, trades=None):
        self.symbol, self.price, self.reserve, self.vol = symbol, price, reserve, vol
        self.age_hours, self.token_ok = age_hours, token_ok
        self.ohlcv = ohlcv if ohlcv is not None else [
            {"ts": i * 3600, "open": 1.0, "high": 1.01, "low": 0.99, "close": 1.0, "volume": 10.0}
            for i in range(24)
        ]
        self.trades = trades if trades is not None else [
            {"kind": "buy", "volume_usd": 5.0, "block_ts": "t"} for _ in range(30)
        ]

    def token_info(self, mint):
        if not self.token_ok:
            return _answer({"data": {}}, layer="geckoterminal")
        return _answer({"data": {"attributes": {"address": mint, "symbol": self.symbol,
                                                "name": self.symbol + " token",
                                                "price_usd": self.price, "decimals": 6}}})

    def token_metadata_by_contract(self, mint):
        return _answer({"symbol": self.symbol, "name": self.symbol, "platforms": {"solana": mint},
                        "market_data": {"current_price": {"usd": self.price}}}, layer="coingecko-public")

    def token_pools(self, mint):
        return _answer({"data": [{"attributes": {
            "address": POOL, "name": f"{self.symbol}/SOL", "reserve_in_usd": self.reserve,
            "volume_usd": {"h24": self.vol}, "pool_created_at": None,
            "base_token_price_usd": self.price, "price_change_percentage": {"h1": 1.0, "h24": 2.0},
            "transactions": {"h24": {"buys": 10, "sells": 10}},
        }, "relationships": {"dex": {"data": {"id": "raydium"}},
                            "base_token": {"data": {"id": f"solana_{mint}", "symbol": self.symbol}}},
            "id": f"solana_{POOL}"}]})

    def pool(self, pool_address):
        import time
        created = time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                time.gmtime(time.time() - self.age_hours * 3600))
        return _answer({"data": {"attributes": {
            "address": pool_address, "name": f"{self.symbol}/SOL", "reserve_in_usd": self.reserve,
            "volume_usd": {"h24": self.vol}, "pool_created_at": created,
            "base_token_price_usd": self.price, "price_change_percentage": {"h1": 1.0, "h24": 2.0},
            "transactions": {"h24": {"buys": 10, "sells": 10}},
        }, "relationships": {"dex": {"data": {"id": "raydium"}}}}})

    def pool_ohlcv_hour(self, pool_address, limit=48):
        return _answer({"data": {"attributes": {"ohlcv_list": [
            [c["ts"], c["open"], c["high"], c["low"], c["close"], c["volume"]] for c in self.ohlcv]}}})

    def pool_trades(self, pool_address, limit=300):
        return _answer({"data": [{"attributes": t} for t in self.trades]})

    def sol_price_usd(self):
        return _answer({"solana": {"usd": 150.0}}, layer="coingecko-public")


class FakeRpc:
    def __init__(self, *, mint_authority=(), freeze_authority=(), token2022=False,
                 extensions=(), permanent_delegate=None, top1=5.0, top10=20.0,
                 supply_ui=1_000_000.0, decimals=6):
        self.mint_authority, self.freeze_authority = mint_authority, freeze_authority
        self.token2022, self.extensions = token2022, list(extensions)
        self.permanent_delegate = permanent_delegate
        self.top1, self.top10, self.supply_ui, self.decimals = top1, top10, supply_ui, decimals

    def _ans(self, value):
        from app.services.solana_rpc import RpcAnswer
        return RpcAnswer(ok=True, value=value, result=_http({"jsonrpc": "2.0", "result": value}))

    def mint_state(self, mint):
        return self._ans({
            "mint": mint, "token_program": "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb" if self.token2022
            else "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
            "is_token_2022": self.token2022,
            "mint_authority": self.mint_authority[0] if self.mint_authority else None,
            "freeze_authority": self.freeze_authority[0] if self.freeze_authority else None,
            "decimals": self.decimals, "supply_ui": self.supply_ui,
            "extensions": self.extensions, "transfer_fee_bps": None,
            "permanent_delegate": self.permanent_delegate, "non_transferable": False,
        })

    def token_supply(self, mint):
        return self._ans({"supply_ui": self.supply_ui, "decimals": self.decimals, "supply_raw": "1"})

    def holder_concentration(self, mint, supply_ui, decimals):
        return self._ans({"top1_pct": self.top1, "top5_pct": self.top1 * 3, "top10_pct": self.top10,
                          "holders_counted": 10, "largest_accounts": []})


class _Leg:
    def __init__(self, ok, amount_in, amount_out, impact=0.0):
        self.ok, self.amount_in, self.amount_out = ok, amount_in, amount_out
        self.price_impact_pct, self.route_count = impact, 1
        self.error = None if ok else "no route"


class _Trip:
    def __init__(self, size_usd, size_sol, buy, sell):
        self.size_usd, self.size_sol, self.buy, self.sell = size_usd, size_sol, buy, sell
        self.buy_result = _http({"outAmount": buy.amount_out}) if buy.ok else None
        self.sell_result = _http({"outAmount": sell.amount_out}) if (sell and sell.ok) else None
        self.tokens_out = buy.amount_out / 1e6 if buy.ok else None
        self.usd_back = (sell.amount_out / 1e9) * 150.0 if (sell and sell.ok) else None
        self.loss_pct = (1 - self.usd_back / size_usd) * 100 if self.usd_back else None


class FakeJup:
    """Round-trip fakes driven by a (buy_ok, sell_ok, loss_pct) policy per size."""

    def __init__(self, policy=None):
        # policy: dict size_usd -> ("buy_ok", "sell_ok", loss_pct) tuples; default trades clean.
        self.policy = policy or {}

    def round_trip(self, token_mint, size_usd, sol_price_usd, token_decimals=6, slippage_bps=100):
        buy_ok, sell_ok, loss = self.policy.get(size_usd, (True, True, 1.0))
        size_sol = size_usd / sol_price_usd
        tokens = int(size_usd * 100 / sol_price_usd * 1e6)  # arbitrary but positive
        buy = _Leg(buy_ok, int(size_sol * 1e9), tokens if buy_ok else 0)
        usd_back_sol = (size_usd * (1 - loss / 100)) / sol_price_usd if sell_ok else 0
        sell = _Leg(sell_ok, tokens, int(usd_back_sol * 1e9)) if sell_ok else _Leg(False, tokens, 0)
        return _Trip(size_usd, size_sol, buy, sell)


def _engine(cg=None, rpc=None, jup=None) -> AgentEngine:
    return AgentEngine(cg=cg or FakeCg(), rpc=rpc or FakeRpc(), jup=jup or FakeJup())


# ---------------------------------------------------------------------------------------------
# Grounding invariant
# ---------------------------------------------------------------------------------------------


def test_fully_live_audit_has_coverage_one():
    rep = _engine().audit(MINT, 1000.0)
    assert rep.grounding_coverage == 1.0, f"expected 1.0, got {rep.grounding_coverage}"


def test_every_rule_cites_a_receipt_in_the_ledger():
    rep = _engine(rpc=FakeRpc(mint_authority=("Auth111",), top1=50.0,
                              top10=90.0), cg=FakeCg(reserve=5_000)).audit(MINT, 1000.0)
    assert rep.rules, "expected several rules to fire"
    known = {c.id for c in rep.citations}
    for r in rep.rules:
        assert r.citation_ids, f"{r.code} fired with no citation"
        for cid in r.citation_ids:
            assert cid in known, f"{r.code} cites unknown {cid}"


def test_rule_finding_model_rejects_empty_citations():
    from pydantic import ValidationError

    from app.models import RuleFinding

    with pytest.raises(ValidationError):
        RuleFinding(code="X", title="t", severity="high", penalty=1.0, detail="d", citation_ids=[])


def test_missing_holder_data_drops_coverage_below_one():
    """An unverified dimension must read as a gap, not as clean."""
    rpc = FakeRpc()
    rpc.holder_concentration = lambda m, s, d: __import__(
        "app.services.solana_rpc", fromlist=["RpcAnswer"]).RpcAnswer(ok=False, error="rate_limited")
    rep = _engine(rpc=rpc).audit(MINT, 1000.0)
    assert rep.grounding_coverage < 1.0


# ---------------------------------------------------------------------------------------------
# Individual rules
# ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("authority,expected", [
    (("Auth111",), "MINT_AUTHORITY_ACTIVE"),
    ((), "MINT_AUTHORITY_ACTIVE"),
])
def test_mint_authority_rule(authority, expected):
    rep = _engine(rpc=FakeRpc(mint_authority=authority)).audit(MINT, 1000.0)
    codes = {r.code for r in rep.rules}
    if authority:
        assert expected in codes
        assert rep.verdict == "BLOCK_HIGH_RISK"
    else:
        assert expected not in codes


def test_freeze_authority_rule_fires_and_does_not_block_alone():
    rep = _engine(rpc=FakeRpc(mint_authority=(), freeze_authority=("Frz111",))).audit(MINT, 1000.0)
    assert "FREEZE_AUTHORITY_ACTIVE" in {r.code for r in rep.rules}
    # A live freeze authority is high severity (−20) but not in the hard-block set.
    assert rep.verdict in {"CAUTION_REDUCE_SIZE", "APPROVE"}


def test_token2022_dangerous_extensions_block():
    rep = _engine(rpc=FakeRpc(token2022=True, extensions=["permanentDelegate"],
                              permanent_delegate="Delegate111")).audit(MINT, 1000.0)
    assert "TOKEN2022_HIGH_RISK_EXT" in {r.code for r in rep.rules}
    assert rep.verdict == "BLOCK_HIGH_RISK"


def test_top10_two_tier_penalty():
    medium = _engine(rpc=FakeRpc(mint_authority=(), top1=5.0, top10=50.0)).audit(MINT, 1000.0)
    high = _engine(rpc=FakeRpc(mint_authority=(), top1=5.0, top10=80.0)).audit(MINT, 1000.0)
    m = next(r for r in medium.rules if r.code == "TOP10_HOLDER_CONCENTRATION")
    h = next(r for r in high.rules if r.code == "TOP10_HOLDER_CONCENTRATION")
    assert m.severity == "medium" and m.penalty == 10.0
    assert h.severity == "high" and h.penalty == 20.0


def test_thin_liquidity_two_tier():
    thin = _engine(cg=FakeCg(reserve=5_000)).audit(MINT, 1000.0)
    very_thin = _engine(cg=FakeCg(reserve=40_000)).audit(MINT, 1000.0)
    a = next(r for r in thin.rules if r.code == "THIN_POOL_LIQUIDITY")
    b = next(r for r in very_thin.rules if r.code == "THIN_POOL_LIQUIDITY")
    assert a.severity == "critical" and a.penalty == 20.0
    assert b.severity == "high" and b.penalty == 12.0


def test_new_pool_age_rule():
    rep = _engine(cg=FakeCg(age_hours=1.0)).audit(MINT, 1000.0)
    assert "ULTRA_NEW_POOL_AGE" in {r.code for r in rep.rules}


def test_wash_turnover_rule():
    # reserve 1M, volume 30M -> 30x turnover
    rep = _engine(cg=FakeCg(reserve=1_000_000, vol=30_000_000)).audit(MINT, 1000.0)
    assert "WASH_VOLUME_ANOMALY" in {r.code for r in rep.rules}


def test_orderflow_skew_rule():
    sells = [{"kind": "sell", "volume_usd": 5.0} for _ in range(30)] + \
            [{"kind": "buy", "volume_usd": 5.0} for _ in range(5)]
    rep = _engine(cg=FakeCg(trades=sells)).audit(MINT, 1000.0)
    assert "TRADE_ORDERFLOW_SKEW" in {r.code for r in rep.rules}


def test_intraday_drawdown_rule():
    candles = [{"ts": i * 3600, "open": 1.0, "high": 1.0, "low": 0.5, "close": 0.5, "volume": 1.0}
               for i in range(12)]
    rep = _engine(cg=FakeCg(ohlcv=candles)).audit(MINT, 1000.0)
    assert "OHLCV_INTRADAY_DRAWDOWN" in {r.code for r in rep.rules}


# ---------------------------------------------------------------------------------------------
# The exit trap — the headline failure
# ---------------------------------------------------------------------------------------------


def test_exit_trap_blocks_and_reports_zero_safe_size():
    jup = FakeJup(policy={100.0: (True, True, 1.0),
                          1000.0: (True, False, None),   # buy fills, sell fails
                          5000.0: (True, False, None)})
    rep = _engine(jup=jup).audit(MINT, 1000.0)
    assert "JUPITER_EXIT_ROUTE_TRAP" in {r.code for r in rep.rules}
    assert rep.verdict == "BLOCK_HIGH_RISK"
    assert rep.max_safe_trade_usd == 0.0


def test_round_trip_loss_aborts_above_profile_tolerance():
    # at $1000 the round trip loses 40%, well over balanced's 15% tolerance.
    jup = FakeJup(policy={100.0: (True, True, 1.0),
                          1000.0: (True, True, 40.0),
                          5000.0: (True, True, 60.0)})
    rep = _engine(jup=jup).audit(MINT, 1000.0, "balanced")
    assert "JUPITER_ROUND_TRIP_LOSS" in {r.code for r in rep.rules}
    # The $100 leg cleared, so the max safe size is $100, not the requested $1000.
    assert rep.max_safe_trade_usd == 100.0
    # Approving $1000 when only $100 exits cleanly would be self-contradictory.
    assert rep.verdict == "CAUTION_REDUCE_SIZE"


def test_position_to_liquidity_rule():
    # $5000 into a $100k reserve is 5%, above balanced's 1%.
    rep = _engine(cg=FakeCg(reserve=100_000)).audit(MINT, 5_000.0, "balanced")
    assert "POSITION_TO_LIQUIDITY_RATIO" in {r.code for r in rep.rules}


# ---------------------------------------------------------------------------------------------
# Profiles and verdict boundaries
# ---------------------------------------------------------------------------------------------


def test_conservative_is_stricter_than_aggressive():
    assert PROFILES["conservative"]["approve_at"] > PROFILES["balanced"]["approve_at"]
    assert PROFILES["balanced"]["approve_at"] > PROFILES["aggressive"]["approve_at"]
    assert PROFILES["conservative"]["max_round_trip_loss_pct"] < PROFILES["aggressive"]["max_round_trip_loss_pct"]


def test_clean_token_approves_with_full_score():
    rep = _engine().audit(MINT, 1000.0, "balanced")
    assert rep.rules == []
    assert rep.score == 100.0
    assert rep.verdict == "APPROVE"


def test_memo_has_no_ungrounded_number():
    """The memo is what a human reads; every bullet that states a number must carry a [E#]."""
    rep = _engine(rpc=FakeRpc(mint_authority=("Auth111",), top1=50.0)).audit(MINT, 1000.0)
    memo = rep.memo_markdown
    assert "Data by CoinGecko API" in memo
    # Every rule bullet ends with at least one citation.
    for line in memo.splitlines():
        if line.startswith("- **") and "`" in line:
            assert "[E" in line, f"rule line has no citation: {line}"


def test_ledger_ids_are_stable_and_deduplicated():
    led = EvidenceLedger()
    a = led.add("k1", _http({"x": 1}), "layer", "d")
    b = led.add("k1", _http({"x": 2}), "layer", "d")
    c = led.add("k2", _http({"y": 3}), "layer", "d")
    assert a == b == "E1"
    assert c == "E2"
    assert len(led.receipts) == 2
