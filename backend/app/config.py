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
    solana_rpc_url: str
    jupiter_quote_url: str
    request_timeout_s: float
    cache_ttl_s: int

    @classmethod
    def load(cls) -> "Settings":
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
            solana_rpc_url=os.environ.get("SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com"),
            jupiter_quote_url=os.environ.get("JUPITER_QUOTE_URL", "https://lite-api.jup.ag/swap/v1/quote"),
            request_timeout_s=_env_float("REQUEST_TIMEOUT_S", 20.0),
            cache_ttl_s=_env_int("CACHE_TTL_S", 60),
        )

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
