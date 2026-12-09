"""
Cache reuse: a radar click must not pay twice for the same pool read.

The flow this protects: the radar lists pools (one fetch), a judge clicks a row, and the audit
re-fetches the same pool/profile/ohlcv URLs seconds later. Without reuse that is the same bytes
bought twice and two different digests in the ledger for one document. With the shared client cache,
the second read inside the TTL returns the *same* `HttpResult` object — same sha256, same bytes —
so the evidence chain stays one document, and the audit is faster.
"""
from __future__ import annotations

import json

import app.services.proxy_http as px

from app.config import Settings


def _cfg(ttl: int = 60) -> Settings:
    return Settings(
        port=19341,
        coingecko_pro_api_key=None,
        coingecko_demo_api_key=None,
        proxy_pool_url="http://127.0.0.1:18099/api/proxies?healthy=1",
        use_proxy_pool=False,
        proxy_race_nodes=1,
        proxy_race_waves=1,
        solana_rpc_url="https://api.mainnet-beta.solana.com",
        solana_rpc_fallback_urls=(),
        jupiter_quote_url="https://fake/jup",
        request_timeout_s=5.0,
        cache_ttl_s=ttl,
    )


def test_repeated_get_inside_ttl_reuses_the_same_fetch():
    calls = {"n": 0}

    def attempt(proxy, url, method, body, headers, timeout, expect_json):
        calls["n"] += 1
        return px.HttpResult(url=url, ok=True, status=200,
                             body=json.dumps({"data": [calls["n"]]}).encode(), latency_ms=2)

    client = px.ProxyHttpClient(cfg=_cfg(ttl=60))
    client._attempt = attempt  # type: ignore[assignment]

    a = client.get_json("https://geckoterminal.example.networks/solana/pools/P1")
    b = client.get_json("https://geckoterminal.example.networks/solana/pools/P1")

    assert calls["n"] == 1, "the second read must come from cache, not the wire"
    assert a is b, "the cached result is the same object, so the digest is identical"
    assert a.sha256 == b.sha256


def test_different_urls_do_not_share_a_cache_entry():
    calls = {"n": 0}

    def attempt(proxy, url, method, body, headers, timeout, expect_json):
        calls["n"] += 1
        return px.HttpResult(url=url, ok=True, status=200,
                             body=json.dumps({"u": url}).encode(), latency_ms=2)

    client = px.ProxyHttpClient(cfg=_cfg(ttl=60))
    client._attempt = attempt  # type: ignore[assignment]
    client.get_json("https://x/pool/A")
    client.get_json("https://x/pool/B")
    assert calls["n"] == 2


def test_failures_are_not_cached():
    calls = {"n": 0}

    def attempt(proxy, url, method, body, headers, timeout, expect_json):
        calls["n"] += 1
        return px.HttpResult(url=url, ok=False, status=500, body=b"{}", latency_ms=2, error="HTTP 500")

    client = px.ProxyHttpClient(cfg=_cfg(ttl=60))
    client._attempt = attempt  # type: ignore[assignment]
    client.get_json("https://x/pool/C")
    client.get_json("https://x/pool/C")
    assert calls["n"] == 2, "a failed fetch must be retried, never served from cache"


def test_use_cache_false_bypasses_the_cache():
    """A quote depends on live pool state, so the Jupiter path opts out of caching entirely."""
    calls = {"n": 0}

    def attempt(proxy, url, method, body, headers, timeout, expect_json):
        calls["n"] += 1
        return px.HttpResult(url=url, ok=True, status=200,
                             body=json.dumps({"n": calls["n"]}).encode(), latency_ms=2)

    client = px.ProxyHttpClient(cfg=_cfg(ttl=60))
    client._attempt = attempt  # type: ignore[assignment]
    client.fetch("https://quote/jup", use_cache=False)
    client.fetch("https://quote/jup", use_cache=False)
    assert calls["n"] == 2


def test_cache_expires_after_ttl():
    calls = {"n": 0}

    def attempt(proxy, url, method, body, headers, timeout, expect_json):
        calls["n"] += 1
        return px.HttpResult(url=url, ok=True, status=200,
                             body=json.dumps({"n": calls["n"]}).encode(), latency_ms=2)

    client = px.ProxyHttpClient(cfg=_cfg(ttl=1))
    client._attempt = attempt  # type: ignore[assignment]

    import time

    client.get_json("https://x/pool/D")
    time.sleep(1.15)
    client.get_json("https://x/pool/D")
    assert calls["n"] == 2, "past the TTL the read must go back to the wire"
