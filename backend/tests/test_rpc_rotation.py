"""
Endpoint rotation and cooldown memory for the Solana RPC client.

The public RPC refuses `getTokenLargestAccounts` without a key, and the first public node tried
often answers 429. Both are endpoint-specific failures, so the honest response is to try another
endpoint - never to invent the missing number. These tests pin that behaviour using a fake
transport that answers per URL.
"""
from __future__ import annotations

import json

import pytest

import app.services.proxy_http as px
import app.services.solana_rpc as rpc_mod
from app.config import Settings


def _cfg(endpoints: tuple[str, ...]) -> Settings:
    return Settings(
        port=19341,
        coingecko_pro_api_key=None,
        coingecko_demo_api_key=None,
        proxy_pool_url="http://127.0.0.1:18099/api/proxies?healthy=1",
        use_proxy_pool=False,
        proxy_race_nodes=1,
        proxy_race_waves=1,
        solana_rpc_url=endpoints[0],
        solana_rpc_fallback_urls=tuple(endpoints[1:]),
        jupiter_quote_url="https://fake/jup",
        request_timeout_s=5.0,
        cache_ttl_s=60,
    )


def _ok_result(value: dict):
    return px.HttpResult(url="https://fake", ok=True, status=200,
                         body=json.dumps({"jsonrpc": "2.0", "result": value}).encode(), latency_ms=2)


def _err_result(status: int):
    return px.HttpResult(url="https://fake", ok=False, status=status,
                         body=b'{"error":"rate"}', latency_ms=2)


HOLDER_VALUE = {"value": [
    {"address": "acc1", "amount": "12000000000000", "uiAmount": 12_000_000},
    {"address": "acc2", "amount": "8000000000000", "uiAmount": 8_000_000},
]}


def test_first_endpoint_429_rotates_to_the_next():
    """When endpoint A says 429, endpoint B answers the same call 鈥?no fabricated result."""
    fake = px.ProxyHttpClient.__new__(px.ProxyHttpClient)
    fake.post_json = lambda url, body, **kw: (
        _err_result(429) if url == "https://a.example" else _ok_result(HOLDER_VALUE)
    )
    rpc = rpc_mod.SolanaRpc(cfg=_cfg(("https://a.example", "https://b.example")), client=fake)
    rpc._min_gap_s = 0.0

    import time as _t

    real_sleep = _t.sleep
    _t.sleep = lambda s: None
    try:
        ans = rpc._call("getTokenAccountsByOwner", ["wallet", {"programId": "P"}])
    finally:
        _t.sleep = real_sleep
    assert ans.ok is True
    assert ans.value == HOLDER_VALUE


def test_endpoint_cooldown_is_remembered():
    """A node that just 429'd is skipped on the next call while hot nodes are still available."""
    hot_calls = {"n": 0}

    fake = px.ProxyHttpClient.__new__(px.ProxyHttpClient)

    def post(url, body, **kw):
        if url == "https://a.example":
            return _err_result(429)
        hot_calls["n"] += 1
        return _ok_result(HOLDER_VALUE)

    fake.post_json = post
    rpc = rpc_mod.SolanaRpc(cfg=_cfg(("https://a.example", "https://b.example")), client=fake)
    rpc._min_gap_s = 0.0

    rpc._call("getTokenAccountsByOwner", ["wallet", {"programId": "P"}])
    # The first endpoint is now cooling; the next call should go straight to the hot one.
    assert rpc._cooldown_until.get("https://a.example", 0) > 0
    before = hot_calls["n"]
    rpc._call("getAccountInfo", ["mint", {"encoding": "jsonParsed"}])
    assert hot_calls["n"] == before + 1, "the cooling endpoint must not have been asked again"


def test_method_blocked_endpoint_cools_longer():
    """
    403 is method-gated, not a transient 429 鈥?cool that endpoint longer.

    A *single* endpoint refusing is also not the same as the method being blocked everywhere: as
    long as one endpoint answers, the method must not be memoised as blocked.
    """
    fake = px.ProxyHttpClient.__new__(px.ProxyHttpClient)
    fake.post_json = lambda url, body, **kw: (
        _err_result(403) if url == "https://a.example" else _ok_result(HOLDER_VALUE)
    )
    rpc = rpc_mod.SolanaRpc(cfg=_cfg(("https://a.example", "https://b.example")), client=fake)
    rpc._min_gap_s = 0.0
    ans = rpc._call("getTokenAccountsByOwner", ["wallet", {"programId": "P"}])
    assert ans.ok is True
    assert rpc._cooldown_until.get("https://a.example", 0) > 0
    assert "getTokenAccountsByOwner" not in rpc._blocked_methods


def test_all_endpoints_refused_still_reports_unverified():
    """If every endpoint refuses, the answer is a stated failure 鈥?never a made-up number."""
    fake = px.ProxyHttpClient.__new__(px.ProxyHttpClient)
    fake.post_json = lambda url, body, **kw: _err_result(429)
    rpc = rpc_mod.SolanaRpc(cfg=_cfg(("https://a.example", "https://b.example")), client=fake)
    rpc._min_gap_s = 0.0
    captured: dict = {}

    # Skip the real backoff sleeps so the test stays fast; keep the failure semantics.
    import time as _t
    real_sleep = _t.sleep
    _t.sleep = lambda s: None
    try:
        captured["ans"] = rpc._call("getTokenAccountsByOwner", ["wallet", {"programId": "P"}])
    finally:
        _t.sleep = real_sleep
    assert captured["ans"].ok is False
    assert captured["ans"].error == "rate_limited"


def test_endpoints_are_deduplicated_in_settings():
    cfg = _cfg(("https://a.example", "https://a.example", "https://b.example"))
    assert cfg.solana_rpc_endpoints == ("https://a.example", "https://b.example")


def test_uniformly_blocked_method_is_remembered_and_skipped():
    """
    A method every endpoint refuses is asked once more, then short-circuited for 10 minutes.

    This is what turns a 162-second blind audit on `getTokenLargestAccounts` into a fast, honest
    "unverified" 鈥?the report still states the gap, it just stops burning minutes proving it.
    """
    calls = {"n": 0}

    fake = px.ProxyHttpClient.__new__(px.ProxyHttpClient)

    def post(url, body, **kw):
        calls["n"] += 1
        return _err_result(403)

    fake.post_json = post
    rpc = rpc_mod.SolanaRpc(cfg=_cfg(("https://a.example", "https://b.example")), client=fake)
    rpc._min_gap_s = 0.0

    import time as _t

    real_sleep = _t.sleep
    _t.sleep = lambda s: None
    try:
        first = rpc._call("getTokenAccountsByOwner", ["wallet", {"programId": "P"}])
        after_first = calls["n"]
        second = rpc._call("getTokenAccountsByOwner", ["wallet", {"programId": "P"}])
        after_second = calls["n"]
    finally:
        _t.sleep = real_sleep

    assert first.ok is False and second.ok is False
    assert "getTokenAccountsByOwner" in rpc._blocked_methods
    # The memoised path answers without touching the wire at all.
    assert (after_second - after_first) == 0


def test_a_different_method_is_not_short_circuited():
    """The block memory is per-method: one blocked method must not blind the others."""
    fake = px.ProxyHttpClient.__new__(px.ProxyHttpClient)

    def post(url, body, **kw):
        method = (body or {}).get("method") if isinstance(body, dict) else None
        if method == "getTokenAccountsByOwner":
            return _err_result(403)
        return _ok_result({"ok": True})

    fake.post_json = post
    rpc = rpc_mod.SolanaRpc(cfg=_cfg(("https://a.example",)), client=fake)
    rpc._min_gap_s = 0.0

    import time as _t

    real_sleep = _t.sleep
    _t.sleep = lambda s: None
    try:
        rpc._call("getTokenAccountsByOwner", ["wallet", {"programId": "P"}])
        ok = rpc._call("getAccountInfo", ["mint", {"encoding": "jsonParsed"}])
        # The blocked method answers from memory, the healthy one still hits the wire.
        blocked_again = rpc._call("getTokenAccountsByOwner", ["wallet", {"programId": "P"}])
    finally:
        _t.sleep = real_sleep
    assert ok.ok is True
    assert blocked_again.ok is False
    assert "uniformly blocked" in (blocked_again.error or "")

