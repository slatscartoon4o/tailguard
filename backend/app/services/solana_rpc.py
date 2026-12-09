"""
Solana JSON-RPC, for the things only the chain can answer.

The five questions this module settles, and why each needs the chain rather than an aggregator:

* Is the mint authority still live? (an aggregator that hides it is the exact failure mode this
  product exists to catch)
* Is the freeze authority still live?
* Is this a Token-2022 mint, and does it carry transfer-fee, permanent-delegate or
  non-transferable extensions?
* How concentrated are the top holders?
* What SPL tokens does a wallet actually hold?

The public RPC is rate-limited and answers 429 freely, so every call goes through a small budget:
a request that is refused is recorded as *unavailable*, never retried into the ground and never
substituted with an estimate. A missing authority answer makes the audit say "unverified", which is
a different and more honest statement than "safe".
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from ..config import Settings, settings
from .proxy_http import HttpResult, ProxyHttpClient, http_client

TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022_PROGRAM = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"


@dataclass
class RpcAnswer:
    ok: bool
    value: Any = None
    error: str | None = None
    result: HttpResult | None = None
    layer: str = "solana-rpc"


def _lamports_ui(amount: str | None, decimals: int | None) -> float | None:
    if amount is None or decimals is None:
        return None
    try:
        return int(amount) / (10 ** decimals)
    except (TypeError, ValueError):
        return None


class SolanaRpc:
    def __init__(self, cfg: Settings | None = None, client: ProxyHttpClient | None = None) -> None:
        self._cfg = cfg or settings()
        self._http = client or http_client()
        self._next_allowed = 0.0
        # The public endpoint allows roughly one call a second sustained; stay under it.
        self._min_gap_s = 0.75
        self._consecutive_429 = 0

    def _call(self, method: str, params: list[Any]) -> RpcAnswer:
        # A 429 is a "slow down", not a "no". Back off and try again a bounded number of times,
        # because a single missed read degrades the audit from "verified" to "unverified" and the
        # public endpoint 429s freely under even light use. Four attempts with growing gaps is
        # enough to ride out a short burst without making a genuinely down endpoint stall the audit.
        last: RpcAnswer | None = None
        for attempt in range(4):
            last = self._call_once(method, params)
            if last.ok:
                return last
            if last.error == "rate_limited" and attempt < 3:
                time.sleep(min(1.5 * (2 ** attempt), 8.0))  # 1.5, 3, 6 s
                continue
            break
        return last or RpcAnswer(ok=False, error="rpc failed")

    def _call_once(self, method: str, params: list[Any]) -> RpcAnswer:
        wait = self._next_allowed - time.time()
        if wait > 0:
            time.sleep(wait)
        self._next_allowed = time.time() + self._min_gap_s
        res = self._http.post_json(self._cfg.solana_rpc_url, {"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
        if not res.ok:
            if res.status == 429:
                self._consecutive_429 += 1
                # Back off geometrically, capped, so a burst does not wall off the whole audit.
                self._next_allowed = time.time() + min(2.0 * self._consecutive_429, 8.0)
                return RpcAnswer(ok=False, error="rate_limited", result=res)
            return RpcAnswer(ok=False, error=res.error or "rpc failed", result=res)
        self._consecutive_429 = 0
        try:
            body = res.json()
        except Exception as e:  # noqa: BLE001
            return RpcAnswer(ok=False, error=f"unparseable rpc body: {e}", result=res)
        if body.get("error"):
            return RpcAnswer(ok=False, error=str(body["error"].get("message") or body["error"]), result=res)
        return RpcAnswer(ok=True, value=body.get("result"), result=res)

    # -- mint authority / token-2022 ----------------------------------------------------------
    def mint_state(self, mint: str) -> RpcAnswer:
        ans = self._call("getAccountInfo", [mint, {"encoding": "jsonParsed"}])
        if not ans.ok:
            return ans
        value = ((ans.value or {}).get("value")) or {}
        data = (value.get("data") or {})
        parsed = (data.get("parsed") or {}) if isinstance(data, dict) else {}
        info = parsed.get("info") or {}
        owner = value.get("owner")
        state: dict[str, Any] = {
            "mint": mint,
            "token_program": owner,
            "is_token_2022": owner == TOKEN_2022_PROGRAM,
            "mint_authority": info.get("mintAuthority"),
            "freeze_authority": info.get("freezeAuthority"),
            "decimals": info.get("decimals"),
            "supply_raw": info.get("supply"),
            "supply_ui": _lamports_ui(info.get("supply"), info.get("decimals")),
            "extensions": [],
            "transfer_fee_bps": None,
            "permanent_delegate": None,
            "non_transferable": False,
        }
        for ext in info.get("extensions") or []:
            name = ext.get("extension")
            if not name:
                continue
            state["extensions"].append(name)
            st = ext.get("state") or {}
            if name == "transferFeeConfig":
                older = (st.get("olderTransferFee") or {}).get("transferFeeBasisPoints")
                if older is not None:
                    state["transfer_fee_bps"] = float(older)
            elif name == "permanentDelegate":
                state["permanent_delegate"] = st.get("delegate")
            elif name == "nonTransferable":
                state["non_transferable"] = True
        return RpcAnswer(ok=True, value=state, result=ans.result)

    # -- supply and holders -------------------------------------------------------------------
    def token_supply(self, mint: str) -> RpcAnswer:
        ans = self._call("getTokenSupply", [mint])
        if not ans.ok:
            return ans
        value = (ans.value or {}).get("value") or {}
        return RpcAnswer(
            ok=True,
            value={
                "supply_raw": value.get("amount"),
                "decimals": value.get("decimals"),
                "supply_ui": value.get("uiAmount"),
            },
            result=ans.result,
        )

    def largest_accounts(self, mint: str) -> RpcAnswer:
        ans = self._call("getTokenLargestAccounts", [mint])
        if not ans.ok:
            return ans
        return RpcAnswer(ok=True, value=(ans.value or {}).get("value") or [], result=ans.result)

    def holder_concentration(self, mint: str, supply_ui: float | None, decimals: int | None) -> RpcAnswer:
        """
        Top-1/5/10 share of supply, using the largest accounts the RPC returns.

        Two honesty notes baked into the output rather than the prose: the RPC does not say whether
        an account is a pool vault or a burn address, so a large holder *may* be benign; and it
        returns at most 20 accounts, so "top 10" is a top 10 of that list, not of every wallet.
        """
        ans = self.largest_accounts(mint)
        if not ans.ok:
            return ans
        accounts = ans.value or []
        rows: list[dict] = []
        for acc in accounts[:20]:
            ui = acc.get("uiAmount")
            if ui is None:
                ui = _lamports_ui(acc.get("amount"), decimals)
            rows.append({"address": acc.get("address"), "ui_amount": ui})
        if supply_ui and supply_ui > 0:
            def pct(n: int) -> float | None:
                if len(rows) < n:
                    return None
                return sum((r["ui_amount"] or 0.0) for r in rows[:n]) / supply_ui * 100.0
            top1, top5, top10 = pct(1), pct(5), pct(10)
        else:
            top1 = top5 = top10 = None
        return RpcAnswer(
            ok=True,
            value={
                "top1_pct": top1,
                "top5_pct": top5,
                "top10_pct": top10,
                "holders_counted": len(rows),
                "largest_accounts": rows,
            },
            result=ans.result,
        )

    # -- wallet -------------------------------------------------------------------------------
    def token_accounts_by_owner(self, wallet: str, program_id: str | None = None) -> RpcAnswer:
        """
        Every token account the wallet owns under one token program.

        Token-2022 mints live under their own program, so a wallet scan that only asks the classic
        program silently omits exactly the tokens most likely to carry transfer restrictions. The
        caller asks twice — once per program — and merges.
        """
        ans = self._call("getTokenAccountsByOwner",
                         [wallet, {"programId": program_id or TOKEN_PROGRAM}, {"encoding": "jsonParsed"}])
        if not ans.ok:
            return ans
        accounts = ((ans.value or {}).get("value")) or []
        out: list[dict] = []
        for acc in accounts:
            info = (acc.get("account") or {}).get("data", {}).get("parsed", {}).get("info", {})
            amount = info.get("tokenAmount") or {}
            out.append(
                {
                    "mint": info.get("mint"),
                    "amount_ui": amount.get("uiAmount"),
                    "decimals": amount.get("decimals"),
                }
            )
        return RpcAnswer(ok=True, value=out, result=ans.result)


def default_rpc() -> SolanaRpc:
    return SolanaRpc()
