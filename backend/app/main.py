"""
The HTTP surface: one FastAPI app that serves the API and the built frontend.

Route map:

    GET  /healthz                  liveness + tier report (no secrets)
    GET  /api/presets              seeds for the UI: example mints, profile defaults, tier
    GET  /api/radar/pools          trending or new Solana pools
    GET  /api/search               pool search by token name/symbol
    POST /api/agent/audit          the full grounded audit, one response
    GET  /api/agent/audit/stream   the same audit as Server-Sent Events, step by step
    POST /api/wallet/audit         wallet exposure scan
    POST /api/mcp/invoke           the MCP tools callable over HTTP (same handlers as stdio)
    GET  /                         the built frontend
    GET  /assets/*                 the built frontend's static files

The frontend is served from `frontend/dist` when present. In development the Vite server on :19342
proxies /api here, so both paths work.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .config import settings
from .models import Health, RadarResponse, WalletAuditReport
from .services.agent_engine import AgentEngine, audit_stream
from .services.coingecko import CoinGeckoClient, read_pools
from .services.proxy_http import http_client
from .services.wallet_guard import WalletGuard

APP_VERSION = "1.0.0"

app = FastAPI(
    title="TailGuard",
    version=APP_VERSION,
    description="Grounded Solana long-tail token due-diligence and trade-guard agent. Data by CoinGecko API.",
)

# The dev frontend runs on a different port; allow it. Credentials are never used, so a wildcard is
# safe here — there is no cookie or key to leak.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)

# Example mints for the UI. Real, well-known Solana long-tail tokens so a judge's first click shows
# a real audit rather than a placeholder error.
EXAMPLE_MINTS = [
    {"mint": "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN", "symbol": "JUP", "name": "Jupiter"},
    {"mint": "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263", "symbol": "BONK", "name": "Bonk"},
    {"mint": "EKpQGSJtjMFqKZ9KQanSqYXRcF8fBopzLHYxdM65zcjm", "symbol": "WIF", "name": "dogwifhat"},
]


# ---------------------------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------------------------


class AuditRequest(BaseModel):
    mint: str = Field(min_length=32, max_length=48, description="Solana mint address")
    trade_size_usd: float = Field(default=1000.0, gt=0, le=10_000_000)
    risk_profile: str = Field(default="balanced", pattern="^(conservative|balanced|aggressive)$")


class WalletRequest(BaseModel):
    wallet_address: str = Field(min_length=32, max_length=48)
    risk_profile: str = Field(default="balanced", pattern="^(conservative|balanced|aggressive)$")


class McpInvokeRequest(BaseModel):
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------------------------
# Health and presets
# ---------------------------------------------------------------------------------------------


@app.get("/healthz", response_model=Health)
def healthz() -> Health:
    cfg = settings()
    info = cfg.describe()
    return Health(
        ok=True,
        version=APP_VERSION,
        coingecko_tier=info["coingecko_tier"],
        proxy_pool_enabled=info["proxy_pool_enabled"],
        proxy_nodes=http_client().node_count(),
        solana_rpc=cfg.solana_rpc_url,
        data_by="CoinGecko API",
        timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    )


@app.get("/api/presets")
def presets() -> dict[str, Any]:
    from .services.demo_fixture import demo_summary

    cfg = settings()
    return {
        "version": APP_VERSION,
        "coingecko_tier": cfg.coingecko_tier,
        "data_by": "CoinGecko API",
        "example_mints": EXAMPLE_MINTS,
        "risk_profiles": ["conservative", "balanced", "aggressive"],
        "default_trade_size_usd": 1000,
        "stress_sizes_usd": [100, 1000, 5000],
        "demo": demo_summary(),
    }


# ---------------------------------------------------------------------------------------------
# Radar and search
# ---------------------------------------------------------------------------------------------


def _radar(kind: str, limit: int) -> RadarResponse:
    cg = CoinGeckoClient()
    ans = cg.trending_pools(limit) if kind == "trending" else cg.new_pools(limit)
    if not ans.result.ok:
        raise HTTPException(status_code=502, detail=f"radar fetch failed: {ans.result.error}")
    rows = []
    for p in read_pools(ans.result.json())[:limit]:
        reserve = p.get("reserve_usd")
        vol = p.get("volume_24h_usd")
        ratio = (vol / reserve) if (reserve and vol) else None
        tags = []
        if reserve is not None and reserve < 10_000:
            tags.append("thin")
        if p.get("pool_age_hours") is not None and p["pool_age_hours"] < 24:
            tags.append("new")
        if ratio is not None and ratio > 25:
            tags.append("wash-suspect")
        rows.append({
            "pool_address": p.get("pool_address"),
            "name": p.get("name"),
            "symbol": p.get("base_symbol"),
            "mint": p.get("base_mint"),
            "dex": p.get("dex"),
            "reserve_usd": reserve,
            "volume_24h_usd": vol,
            "price_usd": p.get("price_usd"),
            "price_change_1h_pct": p.get("price_change_1h_pct"),
            "price_change_24h_pct": p.get("price_change_24h_pct"),
            "pool_age_hours": p.get("pool_age_hours"),
            "vol_to_liq_ratio": round(ratio, 3) if ratio is not None else None,
            "tags": tags,
            "provenance_id": "E1",
        })
    receipt = ans.result.ledger_entry(ans.layer)
    from .models import EvidenceReceipt

    return RadarResponse(
        kind=kind,  # type: ignore[arg-type]
        rows=rows,  # type: ignore[arg-type]
        citations=[EvidenceReceipt(id="E1", **receipt,
                                   detail=f"{kind} Solana pools from {ans.layer}")],
    )


@app.get("/api/radar/pools", response_model=RadarResponse)
def radar_pools(kind: str = Query("trending", pattern="^(trending|new)$"),
                limit: int = Query(20, ge=1, le=50)) -> RadarResponse:
    return _radar(kind, limit)


@app.get("/api/search")
def search(q: str = Query(min_length=1, max_length=64)) -> dict[str, Any]:
    cg = CoinGeckoClient()
    ans = cg.search_pools(q)
    if not ans.result.ok:
        raise HTTPException(status_code=502, detail=f"search failed: {ans.result.error}")
    rows = read_pools(ans.result.json())[:20]
    return {
        "query": q,
        "count": len(rows),
        "pools": rows,
        "citation": ans.result.ledger_entry(ans.layer),
        "data_by": "CoinGecko API",
    }


# ---------------------------------------------------------------------------------------------
# The audit
# ---------------------------------------------------------------------------------------------


@app.post("/api/agent/audit")
def audit(req: AuditRequest) -> dict[str, Any]:
    engine = AgentEngine()
    report = engine.audit(req.mint, req.trade_size_usd, req.risk_profile)  # type: ignore[arg-type]
    return report.model_dump()


# -- instant demo: the real engine over a labelled fixture, no network needed -------------------
# These routes exist so a judge on a locked-down network still sees the product work. Every
# receipt they return is stamped SNAPSHOT, and the fixture is a worked example — the reasoning
# is the production code path, only the data is fixed (see services/demo_fixture.py).


@app.get("/api/agent/audit/demo")
def audit_demo(trade_size_usd: float = Query(1000.0, gt=0, le=10_000_000),
               risk_profile: str = Query("balanced", pattern="^(conservative|balanced|aggressive)$")
               ) -> dict[str, Any]:
    from .services.demo_fixture import build_demo_report

    return build_demo_report(trade_size_usd, risk_profile).model_dump()


@app.get("/api/agent/audit/demo/stream")
def audit_demo_sse(trade_size_usd: float = Query(1000.0, gt=0, le=10_000_000),
                   risk_profile: str = Query("balanced", pattern="^(conservative|balanced|aggressive)$")):
    """
    The demo as Server-Sent Events.

    The fixture audit itself is instantaneous, so the steps are paced out at 150 ms apiece: the
    point of this route is that a viewer *watches the six-step pipeline land*, in the same event
    protocol the live audit uses, and finishes in under 1.5 s with no network at all.
    """
    from .services.demo_fixture import build_demo_report

    def gen():
        start = {"mint": "demo", "trade_size_usd": trade_size_usd, "risk_profile": risk_profile,
                 "data_mode": "SNAPSHOT"}
        yield f"event: start\ndata: {json.dumps(start)}\n\n"
        try:
            report = build_demo_report(trade_size_usd, risk_profile)
        except Exception as e:  # noqa: BLE001
            yield f"event: error\ndata: {json.dumps({'message': f'{type(e).__name__}: {str(e)[:300]}'})}\n\n"
            return
        # One `step` event per pipeline stage, replacing the running/done pair the live stream
        # emits, so the UI's step list fills in exactly as it does on a live audit.
        seen: dict[int, dict] = {}
        for step in report.steps:
            seen[step.index] = step.model_dump()
        for idx in sorted(seen):
            time.sleep(0.15)
            yield f"event: step\ndata: {json.dumps(seen[idx], ensure_ascii=False, default=str)}\n\n"
        yield f"event: report\ndata: {json.dumps(report.model_dump(), ensure_ascii=False, default=str)}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/agent/audit/stream")
def audit_sse(mint: str = Query(min_length=32, max_length=48),
              trade_size_usd: float = Query(1000.0, gt=0, le=10_000_000),
              risk_profile: str = Query("balanced", pattern="^(conservative|balanced|aggressive)$")):
    """Server-Sent Events: `start`, then one `step` per settled step, then `report` or `error`."""
    engine = AgentEngine()

    def gen():
        for ev in audit_stream(engine, mint, trade_size_usd, risk_profile):  # type: ignore[arg-type]
            payload = json.dumps(ev["data"], ensure_ascii=False, default=str)
            yield f"event: {ev['event']}\ndata: {payload}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---------------------------------------------------------------------------------------------
# Wallet and MCP over HTTP
# ---------------------------------------------------------------------------------------------


@app.post("/api/wallet/audit", response_model=WalletAuditReport)
def wallet_audit(req: WalletRequest) -> WalletAuditReport:
    return WalletGuard().audit(req.wallet_address, risk_profile=req.risk_profile)


@app.get("/api/wallet/audit/demo")
def wallet_audit_demo() -> dict[str, Any]:
    """The five-position mixed-exposure demo portfolio, rolled up by the production WalletGuard."""
    from .services.demo_fixture import demo_wallet_report

    return demo_wallet_report().model_dump()


@app.post("/api/mcp/invoke")
def mcp_invoke(req: McpInvokeRequest) -> dict[str, Any]:
    """The same four MCP tools, reachable over HTTP for the Playground view."""
    from . import mcp_server

    handler = mcp_server._HANDLERS.get(req.name)
    if handler is None:
        raise HTTPException(status_code=404, detail=f"unknown tool: {req.name}")
    try:
        return handler(req.arguments)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"{type(e).__name__}: {str(e)[:300]}") from e


@app.get("/api/mcp/tools")
def mcp_tools() -> dict[str, Any]:
    from . import mcp_server

    return {"tools": [{k: v for k, v in t.items() if k != "handler"} for t in mcp_server.TOOLS]}


# ---------------------------------------------------------------------------------------------
# Static frontend
# ---------------------------------------------------------------------------------------------

# app/main.py -> app/ -> backend/ -> repo root, where frontend/dist lives.
_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"

if _DIST.is_dir():
    # Mount assets under /assets; index.html is served by the catch-all below so client routes work.
    if (_DIST / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=str(_DIST / "assets")), name="assets")

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(str(_DIST / "index.html"))

    @app.get("/{path:path}")
    def spa_fallback(path: str) -> Any:
        # Never shadow the API.
        if path.startswith("api/") or path in {"healthz"}:
            raise HTTPException(status_code=404, detail="not found")
        candidate = _DIST / path
        if candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(_DIST / "index.html"))
else:

    @app.get("/")
    def dev_only() -> JSONResponse:
        return JSONResponse({
            "service": "TailGuard API",
            "version": APP_VERSION,
            "note": "frontend/dist is not built yet; run `npm run build` in frontend/ "
                    "(development UI runs on :19342 via Vite).",
            "data_by": "CoinGecko API",
        })


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="127.0.0.1", port=settings().port, log_level="info")
