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
        # Per-endpoint cooldown. A public RPC that just said 429 or 403 is not asked again until its
        # cooldown expires; the call rotates to the next endpoint instead. This is what turns a
        # method-blocked primary (getTokenLargestAccounts is refused keyless) into a fallback that
        # answers, without ever inventing a number.
        self._cooldown_until: dict[str, float] = {}
        self._endpoints = list(self._cfg.solana_rpc_endpoints)
        self._endpoint_index = 0
        # Methods that no keyless public endpoint serves. Measured 2026-12-09: getTokenLargestAccounts
        # is 429 on all 24 pool nodes and 403/429/521 on 5 public RPCs, while getAccountInfo and
        # getTokenSupply pass on the same nodes. For these, spending minutes proving the refusal is
        # waste, so the client gives each of them one short attempt per audit and reports the gap.
        # The report is still honest: coverage drops and the limitation names the method.
        self._slow_methods = frozenset({"getTokenLargestAccounts"})
        # Method-level block memory. A method that came back uniformly blocked is not re-proved for
        # ten minutes; it answers from memory with a stated error, not an invented number.
        self._blocked_methods: dict[str, float] = {}

    # -- endpoint rotation --------------------------------------------------------------------
    def _ordered_endpoints(self) -> list[str]:
        """Endpoints in rotation order, cooling ones last so a hot primary is skipped, not stalled."""
        now = time.time()
        hot = [u for u in self._endpoints if self._cooldown_until.get(u, 0.0) <= now]
        cold = [u for u in self._endpoints if self._cooldown_until.get(u, 0.0) > now]
        # Honour the rotation cursor so a burst does not retry endpoint #1 on every call.
        start = self._endpoint_index % max(1, len(hot)) if hot else 0
        hot = hot[start:] + hot[:start]
        return hot + cold

    def _note_endpoint_result(self, url: str, ok: bool, status: int | None) -> None:
        if ok:
            self._cooldown_until.pop(url, None)
            return
        if status == 429:
            # 20 s is long enough to step past a rate-limited public node in one audit, short enough
            # that a transient burst does not retire an endpoint for the session.
            self._cooldown_until[url] = time.time() + 20.0
        elif status in (401, 403, 405):
            # A method-blocked or key-gated endpoint will not change its mind this minute.
            self._cooldown_until[url] = time.time() + 60.0

    def _call(self, method: str, params: list[Any]) -> RpcAnswer:
        # A method that every reachable endpoint refused in the last 10 minutes is not asked again
        # until the window expires. Answering from memory (not from the wire) is what makes a
        # keyless-blocked method cost ~0 ms instead of ~170 s: one `_call_once` is already a
        # multi-node race, so retrying it four times across rotations is 70+ node attempts for a
        # refusal that is deterministic. The report still says "unverified" — a stated gap.
        blocked_until = self._blocked_methods.get(method, 0.0)
        if blocked_until > time.time():
            return RpcAnswer(ok=False, error=f"method {method} uniformly blocked on every endpoint "
                                             f"(retry after {int(blocked_until - time.time())}s)",
                             layer="solana-rpc")
        # A method every keyless endpoint refuses is given exactly one short attempt: enough to notice
        # if a node starts serving it, never enough to stall the audit proving a known refusal.
        if method in self._slow_methods:
            # Short timeout too: this method is refused keyless, so a slow node is a dead node.
            ans = self._call_once(method, params, timeout=8.0)
            if ans.ok:
                return ans
            return ans  # the caller reports unverified; coverage drops and the limitation names it
        # Every attempt lands on a different endpoint (the rotation cursor advances inside
        # `_call_once`), so one blocked or rate-limited node costs an attempt, not the answer. A 429
        # additionally earns a backoff before the next endpoint is tried, because rotation alone
        # would hammer the pool. Bounded so a genuinely down RPC cannot stall the audit.
        last: RpcAnswer | None = None
        # Enough attempts to rotate through every configured endpoint once, capped so a large
        # fallback list cannot turn one read into a marathon.
        attempts = max(2, min(6, len(self._endpoints) + 1))
        tried: set[str] = set()
        for attempt in range(attempts):
            endpoint_before = self._ordered_endpoints()[0] if self._ordered_endpoints() else None
            last = self._call_once(method, params)
            if endpoint_before:
                tried.add(endpoint_before)
            if last.ok:
                return last
            # A 429 means "slow down": back off and rotate to another endpoint.
            if last.error == "rate_limited" and attempt < attempts - 1:
                time.sleep(min(1.5 * (2 ** attempt), 8.0))  # 1.5, 3, 6 s
                continue
            # A non-429 blanket refusal (403/405/521) is only worth memoising once we have actually
            # rotated through every endpoint — a single key-gated node must not condemn the method.
            if last.error != "rate_limited" and self._uniformly_blocked(last) \
                    and len(tried) >= len(self._endpoints):
                self._blocked_methods[method] = time.time() + 600.0
                return last
            # Otherwise keep rotating; a later endpoint may answer.
        # A method that failed every attempt with rate limits is equally worth remembering.
        if last is not None and not last.ok and self._uniformly_blocked(last) \
                and len(tried) >= len(self._endpoints):
            self._blocked_methods[method] = time.time() + 600.0
        return last or RpcAnswer(ok=False, error="rpc failed")

    @staticmethod
    def _uniformly_blocked(ans: RpcAnswer) -> bool:
        """True when the failure is a blanket refusal (429/403/405/521), not a data-shaped error."""
        if ans.error == "rate_limited":
            return True
        status = getattr(ans.result, "status", None) if ans.result is not None else None
        if status in {401, 403, 405, 521}:
            return True
        # A raced fetch that every node refused reports the aggregate string rather than one status.
        err = ans.error or ""
        if err.startswith("all ") and "nodes failed" in err:
            blocked_tokens = ("HTTP 401", "HTTP 403", "HTTP 405", "HTTP 429", "HTTP 521")
            return any(tok in err for tok in blocked_tokens)
        return False

    def _call_once(self, method: str, params: list[Any], timeout: float | None = None) -> RpcAnswer:
        wait = self._next_allowed - time.time()
        if wait > 0:
            time.sleep(wait)
        self._next_allowed = time.time() + self._min_gap_s
        endpoints = self._ordered_endpoints() or [self._cfg.solana_rpc_url]
        url = endpoints[0]
        self._endpoint_index = (self._endpoint_index + 1) % max(1, len(self._endpoints))
        extra = {"timeout": timeout} if timeout is not None else {}
        res = self._http.post_json(url, {"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
                                   **extra)
        if not res.ok:
            self._note_endpoint_result(url, ok=False, status=res.status)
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
            self._note_endpoint_result(url, ok=False, status=res.status)
            return RpcAnswer(ok=False, error=f"unparseable rpc body: {e}", result=res)
        if body.get("error"):
            # JSON-RPC error objects (e.g. method not found) are endpoint-specific; cool it and let
            # the next call rotate to an endpoint that supports the method.
            self._note_endpoint_result(url, ok=False, status=None)
            return RpcAnswer(ok=False, error=str(body["error"].get("message") or body["error"]), result=res)
        self._note_endpoint_result(url, ok=True, status=res.status)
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
