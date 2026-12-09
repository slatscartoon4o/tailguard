"""
The one door out to the internet.

Every outbound call in TailGuard leaves through here, which is what makes the provenance ledger
possible: this module is the only place that sees a response's raw bytes, so it is the only place
that can hash them. A number that reaches the UI without a `sha256` from this module is a number
nobody can check, and the ledger will not accept it.

Design notes that matter:

* **Racing, not retrying.** The local pool's own notes record ~27.5% timeouts inside the healthy
  set, so a single node is a coin flip. Several nodes are asked the same question at once and the
  first usable answer wins; the losers are cancelled. That turns a 20 s stall into a 3 s fetch.
* **Loopback is exempt.** The pool itself lives on 127.0.0.1, so proxying a loopback address would
  be a loop. Loopback targets connect directly.
* **Failures are recorded, not retried forever.** A call returns an `HttpResult` either way; the
  caller decides whether a failed fetch is fatal (it is, for any number the audit quotes).
"""
from __future__ import annotations

import concurrent.futures as cf
import hashlib
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from ..config import LOOPBACK_HOSTS, Settings, settings

# ---------------------------------------------------------------------------------------------
# Result shape
# ---------------------------------------------------------------------------------------------


@dataclass
class HttpResult:
    """A fetched document and everything the ledger needs to prove where it came from."""

    url: str
    ok: bool
    status: int | None = None
    body: bytes = b""
    fetched_at: float = field(default_factory=time.time)
    latency_ms: int = 0
    via_proxy: bool = False
    error: str | None = None

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.body).hexdigest()

    def json(self) -> Any:
        return json.loads(self.body)

    def ledger_entry(self, layer: str, endpoint: str | None = None) -> dict:
        """The provenance record a citation is built from."""
        return {
            "endpoint": endpoint or self.url,
            "layer": layer,
            "fetched_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.fetched_at)),
            "http_status": self.status,
            "sha256": self.sha256,
            "bytes": len(self.body),
            "latency_ms": self.latency_ms,
            "via_proxy": self.via_proxy,
        }


# ---------------------------------------------------------------------------------------------
# Proxy nodes
# ---------------------------------------------------------------------------------------------


class ProxyPool:
    """
    The pool's healthy node list, refreshed on a timer.

    A node is a full proxy URL with credentials embedded; it is never logged, never returned to a
    client, and never written to the ledger. `HttpResult.via_proxy` is a boolean for that reason.

    The pool is much larger than one race (measured: 600+ healthy nodes, but a noisy half that fails
    a given target in bursts). So the cache keeps a wider slice than any single race uses, and the
    client can walk it in waves and force a refresh when a wave is entirely dead.
    """

    def __init__(self, cfg: Settings) -> None:
        self._cfg = cfg
        self._nodes: list[str] = []
        self._fetch_ttl = 90.0
        self._last_fetch = 0.0
        self._lock = threading.Lock()

    def enabled(self) -> bool:
        return self._cfg.use_proxy_pool

    def nodes(self, force_refresh: bool = False) -> list[str]:
        """Healthy nodes, fastest first. The list is wider than `proxy_race_nodes` on purpose."""
        if not self.enabled():
            return []
        with self._lock:
            fresh = (time.time() - self._last_fetch) < self._fetch_ttl
            if self._nodes and fresh and not force_refresh:
                return list(self._nodes)
            try:
                # Loopback: connect directly, never through a proxy.
                with urllib.request.urlopen(self._cfg.proxy_pool_url, timeout=15) as r:
                    data = json.load(r)
                items = data.get("items") or []
                items.sort(key=lambda x: x.get("ewma_ms") or 9999)
                # Keep ~3 waves' worth so a dead first wave still leaves fresh candidates.
                width = max(self._cfg.proxy_race_nodes * 3, self._cfg.proxy_race_nodes + 12)
                self._nodes = [x["url"] for x in items[:width]]
                self._last_fetch = time.time()
            except Exception:
                # Keep the last known good list rather than failing every caller.
                self._last_fetch = time.time() - self._fetch_ttl / 2
            return list(self._nodes)

    def count(self) -> int:
        return len(self.nodes())


# ---------------------------------------------------------------------------------------------
# The client
# ---------------------------------------------------------------------------------------------


def _is_loopback(url: str) -> bool:
    host = urllib.parse.urlsplit(url).hostname or ""
    return host in LOOPBACK_HOSTS


def _opener(proxy_url: str | None) -> urllib.request.OpenerDirector:
    if proxy_url is None:
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url})
    )


class ProxyHttpClient:
    """
    Fetch JSON/bytes with racing across several pool nodes.

    A response is accepted only if it is HTTP 200 *and* (when `expect_json`) parses as JSON —
    a captive-portal page or an edge block often answers 200 with HTML, and treating that as data
    is exactly the silent failure the grounding ledger exists to prevent.
    """

    def __init__(self, cfg: Settings | None = None) -> None:
        self._cfg = cfg or settings()
        self._pool = ProxyPool(self._cfg)
        self._cache: dict[str, tuple[float, HttpResult]] = {}
        self._cache_lock = threading.Lock()

    # -- single attempt ----------------------------------------------------------------------
    def _attempt(self, proxy_url: str | None, url: str, method: str, body: bytes | None,
                 headers: dict[str, str], timeout: float, expect_json: bool) -> HttpResult:
        started = time.time()
        req = urllib.request.Request(url, data=body, method=method)
        req.add_header("accept", "application/json")
        for k, v in headers.items():
            req.add_header(k, v)
        if body is not None:
            req.add_header("content-type", "application/json")
        try:
            with _opener(proxy_url).open(req, timeout=timeout) as resp:
                raw = resp.read()
                status = resp.status
        except urllib.error.HTTPError as e:
            raw = e.read() if hasattr(e, "read") else b""
            return HttpResult(
                url=url, ok=False, status=e.code, body=raw, latency_ms=int((time.time() - started) * 1000),
                via_proxy=proxy_url is not None, error=f"HTTP {e.code}",
            )
        except Exception as e:  # noqa: BLE001 - a failed fetch is data here, not a crash
            return HttpResult(
                url=url, ok=False, latency_ms=int((time.time() - started) * 1000),
                via_proxy=proxy_url is not None, error=f"{type(e).__name__}: {str(e)[:120]}",
            )
        latency = int((time.time() - started) * 1000)
        if status != 200:
            return HttpResult(url=url, ok=False, status=status, body=raw, latency_ms=latency,
                              via_proxy=proxy_url is not None, error=f"HTTP {status}")
        if expect_json:
            try:
                json.loads(raw)
            except Exception:
                return HttpResult(
                    url=url, ok=False, status=status, body=raw, latency_ms=latency,
                    via_proxy=proxy_url is not None,
                    error="answered 200 but the body is not JSON (an edge block, not data)",
                )
        return HttpResult(url=url, ok=True, status=status, body=raw, latency_ms=latency,
                          via_proxy=proxy_url is not None)

    # -- public API --------------------------------------------------------------------------
    def fetch(
        self,
        url: str,
        *,
        method: str = "GET",
        params: dict[str, Any] | None = None,
        body: dict | bytes | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
        expect_json: bool = True,
        use_cache: bool = True,
    ) -> HttpResult:
        if params:
            sep = "&" if urllib.parse.urlsplit(url).query else "?"
            url = f"{url}{sep}{urllib.parse.urlencode(params)}"
        if isinstance(body, dict):
            raw_body = json.dumps(body).encode()
        else:
            raw_body = body
        timeout = timeout or self._cfg.request_timeout_s

        cache_key = f"{method} {url} {hashlib.sha256(raw_body or b'').hexdigest()[:16]}"
        if use_cache and self._cfg.cache_ttl_s > 0:
            with self._cache_lock:
                hit = self._cache.get(cache_key)
            if hit and (time.time() - hit[0]) < self._cfg.cache_ttl_s:
                return hit[1]

        if _is_loopback(url) or not self._pool.enabled():
            result = self._attempt(None, url, method, raw_body, headers or {}, timeout, expect_json)
        else:
            result = self._race(url, method, raw_body, headers or {}, timeout, expect_json)

        if use_cache and self._cfg.cache_ttl_s > 0 and result.ok:
            with self._cache_lock:
                self._cache[cache_key] = (time.time(), result)
        return result

    def get_json(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        **kw: Any,
    ) -> HttpResult:
        return self.fetch(url, params=params, headers=headers, **kw)

    def post_json(self, url: str, body: dict, headers: dict[str, str] | None = None,
                  **kw: Any) -> HttpResult:
        return self.fetch(url, method="POST", body=body, headers=headers, **kw)

    # -- racing ------------------------------------------------------------------------------
    def _race(self, url: str, method: str, body: bytes | None, headers: dict[str, str],
              timeout: float, expect_json: bool) -> HttpResult:
        """
        Ask several nodes at once, and keep asking fresh ones until one answers or the pool runs dry.

        A single wave of the fastest nodes is a coin flip on this pool: measured 2026-12-10, the top
        five nodes failed a GeckoTerminal read while a slow node in the same set answered. So this
        runs *waves* — each wave is `proxy_race_nodes` wide, a wave that is entirely dead forces a
        pool refresh, and the whole thing is bounded by an overall deadline so a truly dead network
        still returns a failure rather than hanging. The digest is unchanged: an answer is still an
        answer from one node's bytes.
        """
        deadline = time.time() + (timeout * 2)
        seen: set[str] = set()
        errors: list[str] = []
        wave_size = max(1, self._cfg.proxy_race_nodes)

        # The first pass uses the cached list; later passes refresh it so we stop retrying dead nodes.
        refresh = False
        for _wave in range(self._cfg.proxy_race_waves):
            if time.time() >= deadline:
                break
            nodes = [n for n in self._pool.nodes(force_refresh=refresh) if n not in seen][:wave_size]
            refresh = True  # every wave after the first pulls a fresh list
            if not nodes:
                break
            seen.update(nodes)

            with cf.ThreadPoolExecutor(max_workers=len(nodes)) as ex:
                futures = {
                    ex.submit(self._attempt, node, url, method, body, headers, timeout, expect_json): node
                    for node in nodes
                }
                try:
                    for fut in cf.as_completed(futures, timeout=min(timeout + 5, max(1.0, deadline - time.time()))):
                        try:
                            res = fut.result()
                        except Exception as e:  # noqa: BLE001
                            errors.append(f"{type(e).__name__}")
                            continue
                        if res.ok:
                            for other in futures:
                                other.cancel()
                            return res
                        errors.append(res.error or "failed")
                except cf.TimeoutError:
                    errors.append("race timed out")

        if not seen:
            # No nodes were available at all: try once directly so a pool outage is not fatal.
            return self._attempt(None, url, method, body, headers, timeout, expect_json)
        # Every node failed: report the last shape so the caller can see why.
        joined = ", ".join(sorted(set(errors)))[:200]
        return HttpResult(url=url, ok=False, via_proxy=True, error=f"all {len(seen)} nodes failed: {joined}")

    # -- diagnostics -------------------------------------------------------------------------
    def node_count(self) -> int:
        return self._pool.count()


_client_lock = threading.Lock()
_client: ProxyHttpClient | None = None


def http_client() -> ProxyHttpClient:
    """The process-wide client, so pooling and caching are shared."""
    global _client
    if _client is None:
        with _client_lock:
            if _client is None:
                _client = ProxyHttpClient()
    return _client


def reset_client() -> None:
    """For tests: drop the cached client so a new configuration takes effect."""
    global _client
    with _client_lock:
        _client = None
