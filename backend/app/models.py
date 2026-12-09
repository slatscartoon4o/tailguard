"""
The typed contract every response obeys.

The point of typing `EvidenceReceipt` and hanging a `citation_id` off it is that a risk rule
*cannot* be written without one: the rule engine raises on a missing citation, so "grounded" is a
property of the code rather than a promise in the README.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

RiskLevel = Literal["info", "low", "medium", "high", "critical"]
Verdict = Literal["APPROVE", "CAUTION_REDUCE_SIZE", "BLOCK_HIGH_RISK"]
RiskProfile = Literal["conservative", "balanced", "aggressive"]
DataMode = Literal["LIVE", "SNAPSHOT"]


# ---------------------------------------------------------------------------------------------
# Provenance
# ---------------------------------------------------------------------------------------------


class EvidenceReceipt(BaseModel):
    """One fetch, with everything needed to re-check it by hand."""

    id: str = Field(description="Citation id, e.g. E1. Unique within a report.")
    endpoint: str = Field(description="Exact URL requested.")
    layer: str = Field(description="Which tier answered: coingecko-pro | coingecko-demo | coingecko-public | geckoterminal | solana-rpc | jupiter | snapshot.")
    fetched_at_utc: str
    http_status: int | None = None
    sha256: str = Field(description="SHA-256 of the raw response bytes.")
    bytes: int = 0
    latency_ms: int = 0
    via_proxy: bool = False
    mode: DataMode = "LIVE"
    detail: str | None = Field(default=None, description="What this document was used to show.")
    raw_excerpt: dict[str, Any] | None = Field(
        default=None,
        description="A trimmed view of the payload, enough to re-read the number. Never the whole body.",
    )


class PoolMetrics(BaseModel):
    """The pool-level numbers the radar and the audit both read."""

    pool_address: str
    dex: str
    base_symbol: str | None = None
    base_mint: str | None = None
    quote_symbol: str | None = None
    reserve_usd: float | None = None
    volume_24h_usd: float | None = None
    price_usd: float | None = None
    price_change_1h_pct: float | None = None
    price_change_24h_pct: float | None = None
    created_at: str | None = None
    pool_age_hours: float | None = None
    txns_24h_buys: int | None = None
    txns_24h_sells: int | None = None


class HolderConcentration(BaseModel):
    top1_pct: float | None = None
    top5_pct: float | None = None
    top10_pct: float | None = None
    holders_counted: int = 0
    largest_accounts: list[dict[str, Any]] = Field(default_factory=list)


class MintAuthorityState(BaseModel):
    mint: str
    token_program: str | None = None
    is_token_2022: bool = False
    mint_authority: str | None = None
    freeze_authority: str | None = None
    supply_ui: float | None = None
    decimals: int | None = None
    extensions: list[str] = Field(default_factory=list)
    transfer_fee_bps: float | None = None
    permanent_delegate: str | None = None
    non_transferable: bool = False


class JupiterQuote(BaseModel):
    side: Literal["buy", "sell"]
    input_mint: str
    output_mint: str
    amount_in: int
    amount_out: int
    amount_in_human: float | None = None
    amount_out_human: float | None = None
    price_impact_pct: float | None = None
    route_count: int = 0
    ok: bool = True
    error: str | None = None


class RoundTripStress(BaseModel):
    """A SOL -> token -> SOL round trip at one notional size."""

    size_usd: float
    size_sol: float
    tokens_out: float | None = None
    usd_back: float | None = None
    round_trip_loss_pct: float | None = None
    buy_ok: bool = False
    sell_ok: bool = False
    buy_impact_pct: float | None = None
    sell_impact_pct: float | None = None
    erc: str | None = Field(default=None, description="Citation id for this row's quote.")


# ---------------------------------------------------------------------------------------------
# Rules and verdict
# ---------------------------------------------------------------------------------------------


class RuleFinding(BaseModel):
    code: str
    title: str
    severity: RiskLevel
    penalty: float = 0.0
    detail: str
    citation_ids: list[str] = Field(min_length=1, description="Every finding must cite evidence.")


class AgentStep(BaseModel):
    index: int
    name: str
    status: Literal["pending", "running", "done", "failed", "skipped"]
    detail: str
    citations: list[str] = Field(default_factory=list)
    elapsed_ms: int | None = None


class AuditReport(BaseModel):
    mint: str
    symbol: str | None = None
    name: str | None = None
    data_mode: DataMode = "LIVE"
    risk_profile: RiskProfile = "balanced"
    trade_size_usd: float

    score: float = Field(ge=0, le=100, description="0 = catastrophic, 100 = clean.")
    verdict: Verdict
    max_safe_trade_usd: float | None = None
    max_safe_trade_sol: float | None = None

    steps: list[AgentStep] = Field(default_factory=list)
    pool: PoolMetrics | None = None
    mint_authority: MintAuthorityState | None = None
    holders: HolderConcentration | None = None
    ohlcv_hourly: list[dict[str, Any]] = Field(default_factory=list)
    jupiter_stress: list[RoundTripStress] = Field(default_factory=list)
    rules: list[RuleFinding] = Field(default_factory=list)

    memo_markdown: str = ""
    citations: list[EvidenceReceipt] = Field(default_factory=list)
    grounding_coverage: float = 0.0
    generated_at_utc: str = ""
    limitations: list[str] = Field(
        default_factory=list,
        description="What could not be verified and why. A gap is stated, never hidden behind a clean score.",
    )


class RadarRow(BaseModel):
    pool_address: str
    name: str | None = None
    symbol: str | None = None
    mint: str | None = None
    dex: str | None = None
    reserve_usd: float | None = None
    volume_24h_usd: float | None = None
    price_usd: float | None = None
    price_change_1h_pct: float | None = None
    price_change_24h_pct: float | None = None
    pool_age_hours: float | None = None
    vol_to_liq_ratio: float | None = None
    tags: list[str] = Field(default_factory=list)
    provenance_id: str | None = None


class RadarResponse(BaseModel):
    kind: Literal["trending", "new"]
    rows: list[RadarRow]
    citations: list[EvidenceReceipt]


class WalletTokenRisk(BaseModel):
    mint: str
    symbol: str | None = None
    amount_ui: float | None = None
    audit_score: float | None = None
    verdict: Verdict | None = None
    rules_hit: list[str] = Field(default_factory=list)


class WalletAuditReport(BaseModel):
    wallet_address: str
    data_mode: DataMode = "LIVE"
    tokens_scanned: int = 0
    portfolio_risk_score: float | None = None
    tokens: list[WalletTokenRisk] = Field(default_factory=list)
    citations: list[EvidenceReceipt] = Field(default_factory=list)
    ground_truth_note: str = ""


# ---------------------------------------------------------------------------------------------
# Misc
# ---------------------------------------------------------------------------------------------


class Health(BaseModel):
    ok: bool
    version: str
    coingecko_tier: str
    proxy_pool_enabled: bool
    proxy_nodes: int
    solana_rpc: str
    data_by: str = "CoinGecko API"
    timestamp: str
