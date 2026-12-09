"""
Wallet Risk Guard: audit a wallet's long-tail exposure, not just one token.

The failure this catches is not a single bad token. It is a wallet that looks diversified until you
count the mints: twelve positions, eleven of them rug-shaped, and the holder has no idea which of
them can actually be exited.

## How it works

1. Ask the chain what the wallet holds — twice, once per token program, because Token-2022 mints
   are invisible to a scan that only asks the classic program.
2. Price each holding in USD through CoinGecko, so the report is ordered by what is actually at
   risk rather than by token count.
3. Audit only the long-tail names — the ones this product exists for. A blue-chip or a staked SOL
   derivative gets priced but not audited: running the twelve rules on Wrapped SOL would burn the
   rate limit to learn nothing.
4. Roll the per-token verdicts into one portfolio number that weights by USD exposure, so a
   BLOCK on a $4 dust position does not outweigh a CAUTION on the position that is 90% of the
   wallet.
"""
from __future__ import annotations

import time
from typing import Any

from ..models import EvidenceReceipt, WalletAuditReport, WalletTokenRisk
from .agent_engine import AgentEngine, EvidenceLedger
from .coingecko import CoinGeckoClient, read_token
from .solana_rpc import TOKEN_2022_PROGRAM, TOKEN_PROGRAM, SolanaRpc

# Names whose presence is a blue-chip or a wrapped/staked derivative. They are priced and counted
# but not audited — a full twelve-rule audit of wrapped SOL is a rate limit spent for no signal.
KNOWN_MAJORS = {
    "So11111111111111111111111111111111111111112": "SOL",
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v": "USDC",
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB": "USDT",
    "mSoLzYCxHdYgdzU16g5QSh3i5K3z3KZK7ytfqcJm7So": "mSOL",
    "J1toso1uCk3RLmjorhTtrVwY9HJ7X8V9yYac6Y7kGCPn": "jitoSOL",
    "bSo13r4TkiE4KumL71LsHTPpL2euBYLFx6h9HPnMiFy": "bSOL",
}

# Auditing more than this many long-tail names in one wallet run would take minutes on the public
# rate limit and learn little after the first eight. The rest are listed and priced, not audited.
MAX_AUDITED_TOKENS = 8


class WalletGuard:
    def __init__(self, engine: AgentEngine | None = None, cg: CoinGeckoClient | None = None,
                 rpc: SolanaRpc | None = None) -> None:
        self._cg = cg or CoinGeckoClient()
        self._rpc = rpc or SolanaRpc()
        self._engine = engine or AgentEngine(cg=self._cg, rpc=self._rpc)

    # -- holdings ----------------------------------------------------------------------------
    def _holdings(self, wallet: str, ledger: EvidenceLedger) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for program_id, layer_name in ((TOKEN_PROGRAM, "solana-rpc:token"),
                                       (TOKEN_2022_PROGRAM, "solana-rpc:token-2022")):
            ans = self._rpc.token_accounts_by_owner(wallet, program_id=program_id)
            if not (ans.ok and ans.value):
                continue
            if ans.result is not None and ans.result.ok:
                ledger.add(
                    f"rpc:wallet:{wallet}:{program_id}", ans.result, layer_name,
                    f"token accounts owned by the wallet under {layer_name.split(':')[-1]}",
                    {"accounts": len(ans.value)})
            for acc in ans.value:
                mint = acc.get("mint")
                amount = acc.get("amount_ui")
                if not mint or not amount or amount <= 0:
                    continue
                out.append({"mint": mint, "amount_ui": amount,
                            "decimals": acc.get("decimals"), "program": program_id})
        return out

    def _price(self, mint: str, ledger: EvidenceLedger) -> float | None:
        ans = self._cg.token_info(mint)
        if ans.result.ok:
            price = read_token(ans.result.json()).get("price_usd")
            if price:
                ledger.add(f"gt:price:{mint}", ans.result, ans.layer,
                           "token price in USD", {"price_usd": price})
                return price
        meta = self._cg.token_metadata_by_contract(mint)
        if meta.result.ok:
            price = read_token(meta.result.json()).get("price_usd")
            if price:
                ledger.add(f"cg:price:{mint}", meta.result, meta.layer,
                           "token price in USD via contract lookup", {"price_usd": price})
                return price
        return None

    # -- the scan ----------------------------------------------------------------------------
    def audit(self, wallet: str, risk_profile: str = "balanced",
              data_mode: str = "LIVE") -> WalletAuditReport:
        # The ledger inherits the run's mode, so a wallet scanned over demo fixtures carries
        # SNAPSHOT on every receipt instead of claiming a live fetch it never made.
        ledger = EvidenceLedger(mode=data_mode)
        raw = self._holdings(wallet, ledger)
        rows: list[dict[str, Any]] = []
        for h in raw:
            price = self._price(h["mint"], ledger)
            h["price_usd"] = price
            h["value_usd"] = (h["amount_ui"] * price) if (price and h["amount_ui"]) else None
            h["symbol"] = KNOWN_MAJORS.get(h["mint"])
            rows.append(h)

        # Order by measured USD value; a holding we could not price sinks to the bottom rather than
        # being dropped, so the report never silently loses a position.
        rows.sort(key=lambda r: (r.get("value_usd") or 0), reverse=True)

        long_tail = [r for r in rows if r["mint"] not in KNOWN_MAJORS]
        to_audit = long_tail[:MAX_AUDITED_TOKENS]

        tokens: list[WalletTokenRisk] = []
        for h in rows:
            if h["mint"] in KNOWN_MAJORS:
                tokens.append(WalletTokenRisk(
                    mint=h["mint"], symbol=h["symbol"], amount_ui=h["amount_ui"],
                    audit_score=None, verdict=None, rules_hit=[]))
                continue
            if h not in to_audit:
                tokens.append(WalletTokenRisk(
                    mint=h["mint"], symbol=h["symbol"], amount_ui=h["amount_ui"],
                    audit_score=None, verdict=None, rules_hit=[]))
                continue
            try:
                rep = self._engine.audit(h["mint"], trade_size_usd=100.0,
                                         risk_profile=risk_profile,  # type: ignore[arg-type]
                                         data_mode=data_mode)  # type: ignore[arg-type]
            except Exception:  # noqa: BLE001 - one failed token must not sink the wallet report
                tokens.append(WalletTokenRisk(
                    mint=h["mint"], symbol=h["symbol"], amount_ui=h["amount_ui"],
                    audit_score=None, verdict=None, rules_hit=[]))
                continue
            rep_sym = rep.symbol
            stored = next((t for t in tokens if t.mint == h["mint"]), None)
            row = WalletTokenRisk(
                mint=h["mint"],
                symbol=rep_sym or h["symbol"],
                amount_ui=h["amount_ui"],
                audit_score=rep.score,
                verdict=rep.verdict,
                rules_hit=[r.code for r in rep.rules],
            )
            if stored is not None:
                tokens[tokens.index(stored)] = row
            else:
                tokens.append(row)

        portfolio = self._portfolio_score(tokens, rows)
        audited = sum(1 for t in tokens if t.audit_score is not None)
        note = (f"{len(rows)} holding(s); {audited} long-tail token(s) audited with the twelve rules, "
                f"capped at {MAX_AUDITED_TOKENS} per scan so the public rate limit is not exhausted. "
                f"Blue-chips are priced but not audited.")
        return WalletAuditReport(
            wallet_address=wallet,
            data_mode=data_mode,  # type: ignore[arg-type]
            tokens_scanned=len(rows),
            portfolio_risk_score=portfolio,
            tokens=tokens,
            citations=ledger.receipts,
            ground_truth_note=note,
        )

    # -- roll-up -----------------------------------------------------------------------------
    @staticmethod
    def _portfolio_score(tokens: list[WalletTokenRisk], rows: list[dict[str, Any]]) -> float | None:
        """
        USD-weighted mean of audited scores.

        Weighting by exposure is what makes the number mean "how much of my money is in risky
        things" rather than "how many risky things do I hold". An unaudited holding contributes its
        value to the denominator with a neutral 50, so a wallet that is mostly blue-chip does not
        read as clean merely because the audited remainder was small.
        """
        total = sum((r.get("value_usd") or 0) for r in rows)
        if not rows:
            return None
        by_mint = {r["mint"]: (r.get("value_usd") or 0) for r in rows}
        if total <= 0:
            # No holding could be priced: fall back to an unweighted mean of what was audited.
            scored = [t.audit_score for t in tokens if t.audit_score is not None]
            return round(sum(scored) / len(scored), 2) if scored else None
        weighted = 0.0
        for t in tokens:
            value = by_mint.get(t.mint, 0.0)
            score = t.audit_score if t.audit_score is not None else 50.0
            weighted += value * score
        return round(weighted / total, 2)
