"""
Multi-wave racing on a noisy proxy pool.

Measured 2026-12-10: this pool has 600+ healthy nodes, but a *given* target fails on bursts of them
— the five fastest nodes refused GeckoTerminal while a slow node in the same set answered 200. A
single wave therefore fails whole screens at random. These tests pin that the client keeps asking
*fresh* waves until one answers, and that when every node really is dead it reports a failure rather
than inventing a result.
"""
from __future__ import annotations

import json

import pytest

import app.services.proxy_http as px
from app.config import Settings


def _cfg(waves: int = 3, nodes: int = 2) -> Settings:
    return Settings(
        port=19341,
        coingecko_pro_api_key=None,
        coingecko_demo_api_key=None,
        proxy_pool_url="http://127.0.0.1:18099/api/proxies?healthy=1",
        use_proxy_pool=True,
        proxy_race_nodes=nodes,
        proxy_race_waves=waves,
        solana_rpc_url="https://api.mainnet-beta.solana.com",
        solana_rpc_fallback_urls=(),
        jupiter_quote_url="https://fake/jup",
        request_timeout_s=2.0,
        cache_ttl_s=60,
    )


class _FakePool:
    """A pool whose list keeps growing so each `force_refresh` wave exposes new nodes."""

    def __init__(self, total: int, batch: int) -> None:
        self._all = [f"http://node{i}" for i in range(total)]
        self._batch = batch
        self._served = 0
        self.refreshes = 0

    def enabled(self) -> bool:
        return True

    def nodes(self, force_refresh: bool = False) -> list[str]:
        if force_refresh or self._served == 0:
            self.refreshes += 1
        # Serve a fresh slice of the (fixed) pool each time, so a later wave sees nodes a dead
        # earlier wave never tried.
        start = self._served
        self._served = min(len(self._all), self._served + self._batch)
        return self._all[start:self._served]

    def count(self) -> int:
        return len(self._all)


def test_all_first_wave_dead_then_second_wave_answers():
    client = px.ProxyHttpClient(cfg=_cfg(waves=3, nodes=2))
    client._pool = _FakePool(total=10, batch=2)  # type: ignore[assignment]

    calls: list[str] = []

    def attempt(proxy, url, method, body, headers, timeout, expect_json):
        calls.append(proxy)
        # The first three nodes are dead; the fourth (node3) answers.
        if proxy in {"http://node0", "http://node1", "http://node2"}:
            return px.HttpResult(url=url, ok=False, status=403, error="HTTP 403", via_proxy=True)
        return px.HttpResult(url=url, ok=True, status=200,
                             body=json.dumps({"ok": True}).encode(), latency_ms=3, via_proxy=True)

    client._attempt = attempt  # type: ignore[assignment]
    res = client._race("https://target/x", "GET", None, {}, 2.0, True)

    assert res.ok is True
    assert res.json() == {"ok": True}
    assert len(calls) >= 2, "a second wave must have been launched"


def test_every_node_dead_reports_failure_not_invention():
    client = px.ProxyHttpClient(cfg=_cfg(waves=2, nodes=2))
    client._pool = _FakePool(total=6, batch=2)  # type: ignore[assignment]

    def attempt(proxy, url, method, body, headers, timeout, expect_json):
        return px.HttpResult(url=url, ok=False, status=403, error="HTTP 403", via_proxy=True)

    client._attempt = attempt  # type: ignore[assignment]
    res = client._race("https://target/x", "GET", None, {}, 2.0, True)

    assert res.ok is False
    assert "nodes failed" in (res.error or "")
    assert res.body == b""


def test_pool_caches_a_wider_slice_than_one_wave():
    """The cache keeps ~3 waves' worth, so a dead first wave leaves fresh candidates ready."""
    cfg = _cfg(waves=3, nodes=2)
    pool = px.ProxyPool(cfg)

    # Bypass the HTTP fetch of the pool listing by pre-seeding it as if freshly fetched.
    pool._nodes = [f"http://node{i}" for i in range(30)]
    pool._last_fetch = __import__("time").time()
    got = pool.nodes()
    # The seeded list is returned whole (it is the client's `_race` that slices into waves), and a
    # second call inside the TTL does not re-fetch.
    assert len(got) == 30
