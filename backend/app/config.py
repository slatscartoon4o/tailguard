"""
Runtime configuration, read once from the environment.

No key is ever hard-coded and no key is ever logged: `Settings.describe()` is what `/healthz`
returns, and it reports the CoinGecko tier by name only.
"""
from __future__ import annotations

import os
from dataclasses import dataclass


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off"}


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    try:
        return int(raw) if raw not in (None, "") else default
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    try:
        return float(raw) if raw not in (None, "") else default
    except ValueError:
        return default


LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "[::1]"})


@dataclass(frozen=True)
class Settings:
    port: int
    coingecko_pro_api_key: str | None
    coingecko_demo_api_key: str | None
    proxy_pool_url: str
    use_proxy_pool: bool
    proxy_race_nodes: int
    proxy_race_waves: int
    solana_rpc_url: str
    solana_rpc_fallback_urls: tuple[str, ...]
    jupiter_quote_url: str
    request_timeout_s: float
    cache_ttl_s: int

    @classmethod
    def load(cls) -> "Settings":
        primary = os.environ.get("SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")
        # Comma-separated backups. The primary is tried first; when it 429s or refuses a method the
        # client rotates to the next endpoint and remembers the cooldown. Order is a preference, not
        # a contract — the first healthy endpoint answers.
        raw_fallbacks = os.environ.get(
            "SOLANA_RPC_FALLBACK_URLS",
            "https://solana-rpc.publicnode.com,"
            "https://api.mainnet-beta.solana.com,"
            "https://solana.drpc.org",
        )
        fallbacks = tuple(
            u.strip() for u in raw_fallbacks.split(",") if u.strip() and u.strip() != primary
        )
        return cls(
            port=_env_int("PORT", 19341),
            coingecko_pro_api_key=os.environ.get("COINGECKO_PRO_API_KEY") or None,
            coingecko_demo_api_key=os.environ.get("COINGECKO_DEMO_API_KEY") or None,
            proxy_pool_url=os.environ.get(
                "PROXY_POOL_URL",
                "http://127.0.0.1:18099/api/proxies?healthy=1&pool=managed_fixed&format=json",
            ),
            use_proxy_pool=_env_bool("USE_PROXY_POOL", True),
            proxy_race_nodes=max(1, _env_int("PROXY_RACE_NODES", 6)),
            proxy_race_waves=max(1, _env_int("PROXY_RACE_WAVES", 3)),
            solana_rpc_url=primary,
            solana_rpc_fallback_urls=fallbacks,
            jupiter_quote_url=os.environ.get("JUPITER_QUOTE_URL", "https://lite-api.jup.ag/swap/v1/quote"),
            request_timeout_s=_env_float("REQUEST_TIMEOUT_S", 20.0),
            cache_ttl_s=_env_int("CACHE_TTL_S", 60),
        )

    @property
    def solana_rpc_endpoints(self) -> tuple[str, ...]:
        """Primary first, then every configured fallback, de-duplicated and order-preserving."""
        seen: list[str] = []
        for url in (self.solana_rpc_url, *self.solana_rpc_fallback_urls):
            if url and url not in seen:
                seen.append(url)
        return tuple(seen)

    @property
    def coingecko_tier(self) -> str:
        if self.coingecko_pro_api_key:
            return "pro"
        if self.coingecko_demo_api_key:
            return "demo"
        return "public"

    def describe(self) -> dict:
        """What /healthz may say. Names and booleans only — never a key, never a proxy credential."""
        return {
            "coingecko_tier": self.coingecko_tier,
            "proxy_pool_enabled": self.use_proxy_pool,
        }


def settings() -> Settings:
    """One process-wide configuration, resolved on first use."""
    global _SETTINGS
    if _SETTINGS is None:
        _SETTINGS = Settings.load()
    return _SETTINGS


_SETTINGS: Settings | None = None
