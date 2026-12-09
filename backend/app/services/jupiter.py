"""
Jupiter round-trip stress test: can the position be exited, and at what cost?

A single quote tells you the entry price. It says nothing about whether the same size can come back
out. So this module quotes the *round trip* — SOL -> token, then token -> SOL with the tokens the
first leg produced — and reports the loss. A token that quotes fine on the way in and fails on the
way out is the precisely dangerous case, and it is invisible to any tool that only quotes buys.

Three notional sizes are tested by default, because the failure is size-dependent: a thin pool may
exit $100 cleanly and trap $50k. The largest size that exits within the caller's tolerance becomes
an input to `max_safe_trade_usd`.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..config import Settings, settings
from .proxy_http import HttpResult, ProxyHttpClient, http_client

SOL_MINT = "So11111111111111111111111111111111111111112"
SOL_DECIMALS = 9


@dataclass
class QuoteLeg:
    ok: bool
    amount_in: int
    amount_out: int
    price_impact_pct: float | None
    route_count: int
    error: str | None = None
    result: HttpResult | None = None


@dataclass
class RoundTrip:
    size_usd: float
    size_sol: float
    buy: QuoteLeg
    sell: QuoteLeg | None
    tokens_out: float | None
    usd_back: float | None
    loss_pct: float | None
    buy_result: HttpResult | None
    sell_result: HttpResult | None


class JupiterClient:
    def __init__(self, cfg: Settings | None = None, client: ProxyHttpClient | None = None) -> None:
        self._cfg = cfg or settings()
        self._http = client or http_client()

    def _quote(self, input_mint: str, output_mint: str, amount: int, slippage_bps: int = 100) -> QuoteLeg:
        res = self._http.get_json(
            self._cfg.jupiter_quote_url,
            params={
                "inputMint": input_mint,
                "outputMint": output_mint,
                "amount": str(amount),
                "slippageBps": str(slippage_bps),
            },
            # A quote depends on live pool state; serving a 60 s cache would misreport a moving market.
            use_cache=False,
        )
        if not res.ok:
            return QuoteLeg(ok=False, amount_in=amount, amount_out=0, price_impact_pct=None, route_count=0,
                            error=res.error or "quote failed", result=res)
        try:
            body = res.json()
        except Exception as e:  # noqa: BLE001
            return QuoteLeg(ok=False, amount_in=amount, amount_out=0, price_impact_pct=None, route_count=0,
                            error=f"unparseable quote: {e}", result=res)
        try:
            out = int(body.get("outAmount") or 0)
        except (TypeError, ValueError):
            out = 0
        impact = body.get("priceImpactPct")
        try:
            impact = float(impact) if impact is not None else None
        except (TypeError, ValueError):
            impact = None
        return QuoteLeg(
            ok=out > 0,
            amount_in=amount,
            amount_out=out,
            price_impact_pct=impact,
            route_count=len(body.get("routePlan") or []),
            error=None if out > 0 else "no route",
            result=res,
        )

    def round_trip(self, token_mint: str, size_usd: float, sol_price_usd: float,
                   token_decimals: int = 6, slippage_bps: int = 100) -> RoundTrip:
        """
        Quote SOL -> token, then token -> SOL using the tokens the buy produced.

        The output amount is passed back verbatim, so the second leg is priced on the real balance a
        trader would hold, not on a rounded figure. That is what makes the loss number trustworthy.
        """
        if not sol_price_usd or sol_price_usd <= 0:
            raise ValueError("sol_price_usd must be positive")
        size_sol = size_usd / sol_price_usd
        lamports_in = max(1, int(size_sol * (10 ** SOL_DECIMALS)))
        buy = self._quote(SOL_MINT, token_mint, lamports_in, slippage_bps)
        if not buy.ok:
            return RoundTrip(size_usd, size_sol, buy, None, None, None, None, buy.result, None)

        tokens_raw = buy.amount_out
        sell = self._quote(token_mint, SOL_MINT, tokens_raw, slippage_bps)
        tokens_out = tokens_raw / (10 ** token_decimals)
        if not sell.ok:
            # Bought in, could not get out at any size: the exit trap, stated as a number-shaped fact.
            return RoundTrip(size_usd, size_sol, buy, sell, tokens_out, None, None,
                             buy.result, sell.result)

        usd_back = (sell.amount_out / (10 ** SOL_DECIMALS)) * sol_price_usd
        loss_pct = (1.0 - (usd_back / size_usd)) * 100.0 if size_usd else None
        return RoundTrip(size_usd, size_sol, buy, sell, tokens_out, usd_back, loss_pct,
                         buy.result, sell.result)


def default_jupiter() -> JupiterClient:
    return JupiterClient()
