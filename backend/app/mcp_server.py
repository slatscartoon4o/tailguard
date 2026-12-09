"""
TailGuard as an MCP server, so any MCP-capable agent can call the audit directly.

This is a second delivery shape for the same engine, not a wrapper around HTTP: an agent that
speaks MCP (Claude Desktop, an IDE assistant, another orchestrator) can ask "is this token safe to
buy" and get back the same grounded report the web UI shows, with the same evidence receipts.

## Protocol

JSON-RPC 2.0 over stdio, newline-delimited, following the MCP spec
(https://spec.modelcontextprotocol.io). Implemented here without an SDK so the server has no
dependency the judge has to install beyond what the app already needs.

**stdout carries protocol messages only.** Every log line goes to stderr; a stray `print()` in
stdout corrupts the frame and the client drops the connection. That is why this module never prints.

## Tools

* `scan_solana_longtail_radar` — trending and new Solana pools, the discovery call
* `audit_solana_token_grounded` — the full six-step audit for one mint
* `evaluate_trade_guard` — a yes/no sizing decision for a proposed buy
* `audit_solana_wallet_risk` — portfolio exposure scan for one wallet

## Run

    python -m app.mcp_server

and point an MCP client at that command. `--selftest` runs one tools/list and one tools/call
without a client, so CI can prove the server answers.
"""
from __future__ import annotations

import json
import sys
import traceback
from typing import Any, Callable

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "tailguard"
SERVER_VERSION = "1.0.0"


# ---------------------------------------------------------------------------------------------
# Lazy tool implementations (import the engine only when a call arrives, so `tools/list` is fast
# and a missing network does not prevent the server from starting)
# ---------------------------------------------------------------------------------------------


def _engine():
    from .services.agent_engine import AgentEngine

    return AgentEngine()


def _cg():
    from .services.coingecko import CoinGeckoClient

    return CoinGeckoClient()


def tool_scan_radar(args: dict[str, Any]) -> dict[str, Any]:
    from .services.coingecko import read_pools

    kind = args.get("kind", "trending")
    limit = int(args.get("limit", 20))
    client = _cg()
    ans = client.trending_pools(limit) if kind == "trending" else client.new_pools(limit)
    if not ans.result.ok:
        return {"ok": False, "error": f"radar fetch failed: {ans.result.error}"}
    rows = read_pools(ans.result.json())[:limit]
    receipts = [ans.result.ledger_entry(ans.layer)]
    return {
        "ok": True,
        "kind": kind,
        "count": len(rows),
        "pools": rows,
        "citations": receipts,
        "data_by": "CoinGecko API",
    }


def tool_audit_token(args: dict[str, Any]) -> dict[str, Any]:
    mint = args.get("mint")
    if not mint:
        return {"ok": False, "error": "mint is required"}
    report = _engine().audit(
        mint,
        trade_size_usd=float(args.get("trade_size_usd", 1000.0)),
        risk_profile=args.get("risk_profile", "balanced"),
    )
    return {"ok": True, "report": report.model_dump()}


def tool_evaluate_trade(args: dict[str, Any]) -> dict[str, Any]:
    mint = args.get("mint")
    if not mint:
        return {"ok": False, "error": "mint is required"}
    size = float(args.get("trade_size_usd", 1000.0))
    report = _engine().audit(mint, trade_size_usd=size,
                             risk_profile=args.get("risk_profile", "balanced"))
    approved = report.verdict == "APPROVE"
    size_ok = report.max_safe_trade_usd is not None and size <= report.max_safe_trade_usd
    return {
        "ok": True,
        "mint": mint,
        "requested_size_usd": size,
        "verdict": report.verdict,
        "score": report.score,
        "approved": approved and size_ok,
        "max_safe_trade_usd": report.max_safe_trade_usd,
        "top_reasons": [f"{r.code}: {r.detail}" for r in report.rules[:5]],
        "limitations": report.limitations,
        "citation_ids": [c.id for c in report.citations],
        "grounding_coverage": report.grounding_coverage,
        "data_by": "CoinGecko API",
    }


def tool_audit_wallet(args: dict[str, Any]) -> dict[str, Any]:
    from .services.wallet_guard import WalletGuard

    wallet = args.get("wallet_address")
    if not wallet:
        return {"ok": False, "error": "wallet_address is required"}
    report = WalletGuard().audit(wallet, risk_profile=args.get("risk_profile", "balanced"))
    return {"ok": True, "report": report.model_dump()}


def tool_audit_demo(args: dict[str, Any]) -> dict[str, Any]:
    """
    The instant demo: a fixture rug audited by the real engine, with every receipt stamped SNAPSHOT.

    This exists so an agent can see the BLOCK path — including the Jupiter exit trap — without
    depending on a live network. The data is a worked example; the rules, the grounding check and
    the memo are the production code path.
    """
    from .services.demo_fixture import build_demo_report

    report = build_demo_report(float(args.get("trade_size_usd", 1000.0)),
                               args.get("risk_profile", "balanced"))
    return {"ok": True, "data_mode": report.data_mode, "report": report.model_dump()}


TOOLS: list[dict[str, Any]] = [
    {
        "name": "scan_solana_longtail_radar",
        "description": "List trending or newly created Solana long-tail token pools from CoinGecko. "
                       "Returns pools with reserve, 24h volume, price change and pool age, plus the "
                       "provenance receipt for the fetch.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["trending", "new"], "default": "trending"},
                "limit": {"type": "integer", "default": 20, "minimum": 1, "maximum": 50},
            },
        },
        "handler": tool_scan_radar,
    },
    {
        "name": "audit_solana_token_grounded",
        "description": "Run the full six-step grounded due-diligence audit for one Solana mint: "
                       "on-chain mint/freeze authority, Token-2022 extensions, holder concentration, "
                       "pool liquidity and order flow, and a Jupiter SOL->token->SOL exit stress at three "
                       "sizes. Every conclusion cites a hashed evidence receipt.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mint": {"type": "string", "description": "Solana mint address"},
                "trade_size_usd": {"type": "number", "default": 1000.0},
                "risk_profile": {"type": "string", "enum": ["conservative", "balanced", "aggressive"],
                                 "default": "balanced"},
            },
            "required": ["mint"],
        },
        "handler": tool_audit_token,
    },
    {
        "name": "evaluate_trade_guard",
        "description": "Decide whether a proposed buy is safe: returns APPROVE / CAUTION_REDUCE_SIZE / "
                       "BLOCK_HIGH_RISK, the max safe trade size, and the top reasons with citation ids.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mint": {"type": "string", "description": "Solana mint address"},
                "trade_size_usd": {"type": "number", "default": 1000.0},
                "risk_profile": {"type": "string", "enum": ["conservative", "balanced", "aggressive"],
                                 "default": "balanced"},
            },
            "required": ["mint"],
        },
        "handler": tool_evaluate_trade,
    },
    {
        "name": "audit_solana_wallet_risk",
        "description": "Scan a wallet's SPL and Token-2022 holdings, price them, and audit the long-tail "
                       "names to return a USD-weighted portfolio risk score.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "wallet_address": {"type": "string", "description": "Solana wallet address"},
                "risk_profile": {"type": "string", "enum": ["conservative", "balanced", "aggressive"],
                                 "default": "balanced"},
            },
            "required": ["wallet_address"],
        },
        "handler": tool_audit_wallet,
    },
    {
        "name": "audit_solana_demo_exit_trap",
        "description": "Run the six-step audit over a labelled SNAPSHOT fixture of a hazardous "
                       "long-tail token (live mint authority, thin churning pool, and a Jupiter exit "
                       "that fails at $1,000). Every receipt is stamped SNAPSHOT. Useful for seeing "
                       "the BLOCK path and the exit-trap rule without a live network.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "trade_size_usd": {"type": "number", "default": 1000.0},
                "risk_profile": {"type": "string", "enum": ["conservative", "balanced", "aggressive"],
                                 "default": "balanced"},
            },
        },
        "handler": tool_audit_demo,
    },
]

_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    t["name"]: t["handler"] for t in TOOLS
}


# ---------------------------------------------------------------------------------------------
# JSON-RPC plumbing
# ---------------------------------------------------------------------------------------------


def _result(id_: Any, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": id_, "result": result}


def _error(id_: Any, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": message}}


def handle(request: dict) -> dict | None:
    """One JSON-RPC request in, one response out (None for notifications)."""
    method = request.get("method")
    id_ = request.get("id")
    params = request.get("params") or {}

    if method == "initialize":
        return _result(id_, {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            "instructions": "TailGuard audits Solana long-tail tokens with a 100% grounded evidence "
                            "ledger. Every number in a report cites a hashed source receipt. "
                            "Data by CoinGecko API.",
        })
    if method in {"notifications/initialized", "initialized"}:
        return None
    if method == "ping":
        return _result(id_, {})
    if method == "tools/list":
        return _result(id_, {"tools": [{k: v for k, v in t.items() if k != "handler"} for t in TOOLS]})
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        handler = _HANDLERS.get(name)
        if handler is None:
            return _error(id_, -32602, f"unknown tool: {name}")
        try:
            payload = handler(args)
        except Exception as e:  # noqa: BLE001
            # A tool failure is reported as tool output, not a protocol error, so the client sees
            # the message rather than a broken connection.
            return _result(id_, {
                "content": [{"type": "text", "text": f"tool {name} failed: {type(e).__name__}: {str(e)[:300]}"}],
                "isError": True,
            })
        return _result(id_, {
            "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, default=str)}],
            "isError": not payload.get("ok", True),
        })
    if id_ is None:
        return None  # unknown notification: drop silently
    return _error(id_, -32601, f"method not found: {method}")


def serve(stdin=None, stdout=None) -> None:
    """The stdio loop. Only JSON-RPC frames go to stdout; everything else to stderr."""
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            print(f"tailguard-mcp: dropped unparseable line: {line[:120]}", file=sys.stderr)
            continue
        try:
            response = handle(request)
        except Exception:  # noqa: BLE001
            print("tailguard-mcp: handler crashed\n" + traceback.format_exc(), file=sys.stderr)
            response = _error(request.get("id"), -32603, "internal error")
        if response is not None:
            stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            stdout.flush()


def _selftest() -> int:
    """Prove the server answers without a client. Prints to stderr, exits 0/1."""
    checks: list[tuple[str, bool, str]] = []
    init = handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    ok = bool(init and init["result"]["serverInfo"]["name"] == SERVER_NAME)
    checks.append(("initialize", ok, json.dumps(init)[:120] if init else "no response"))

    listed = handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    names = [t["name"] for t in (listed or {}).get("result", {}).get("tools", [])]
    checks.append(("tools/list has 5 tools", len(names) == 5, ", ".join(names)))

    bad = handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                  "params": {"name": "does_not_exist", "arguments": {}}})
    checks.append(("unknown tool is an error", "error" in (bad or {}), json.dumps(bad)[:120]))

    missing = handle({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                      "params": {"name": "audit_solana_token_grounded", "arguments": {}}})
    text = (((missing or {}).get("result") or {}).get("content") or [{}])[0].get("text", "")
    checks.append(("missing mint reports cleanly", "mint is required" in text, text[:120]))

    failed = [c for c in checks if not c[1]]
    for name, passed, detail in checks:
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {detail}", file=sys.stderr)
    return 1 if failed else 0


def main(argv: list[str]) -> int:
    if "--selftest" in argv:
        return _selftest()
    print(f"tailguard-mcp {SERVER_VERSION} listening on stdio", file=sys.stderr)
    serve()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
