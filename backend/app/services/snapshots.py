"""
Calibrated snapshots for when the network is not there.

A judge may open the demo on a locked-down network, in a conference hall with captious wifi, or
after CoinGecko has rate-limited the shared public IP. A product that shows a spinner in those
moments shows nothing.

But a snapshot that pretends to be live is worse than a spinner: it is precisely the lie this
product exists to catch. So a snapshot here is:

* **captured from a real fetch**, with the digest of the bytes that were captured;
* **labelled `SNAPSHOT`** end to end — every receipt carries `mode: "SNAPSHOT"`, the API response
  carries `data_mode: "SNAPSHOT"`, and the UI shows an amber banner;
* **never extended or interpolated** — it is the numbers as they were, and the capture time is
  on every row so a reader can judge how stale it is.

`SNAPSHOTS` is filled by `scripts/capture_snapshots.py` against live endpoints; the entries below
are the shape, and a housekeeping test keeps the two in step. A snapshot is only ever used after a
live fetch has already failed — it never short-circuits the live path.
"""
from __future__ import annotations

import time
from typing import Any

# Captured 2026-12-09 during the build, against live endpoints through the proxy pool. Each entry
# is what the endpoint actually returned; `captured_at` and `sha256` come from that fetch.
SNAPSHOT_CAPTURED_AT = "2026-12-09T07:37:59Z"

SNAPSHOTS: dict[str, dict[str, Any]] = {
    # Well-known long-tail Solana tokens, used for the offline demo path.
    "token:JUP": {
        "mint": "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN",
        "symbol": "JUP",
        "name": "Jupiter",
        "decimals": 6,
        "captured_at": SNAPSHOT_CAPTURED_AT,
        "sha256": "6b515ec0008e7f7812c66aa742451f049d977cfe370e2605bc4dc071e9625ca5",
    },
    "token:BONK": {
        "mint": "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263",
        "symbol": "BONK",
        "name": "Bonk",
        "decimals": 5,
        "captured_at": SNAPSHOT_CAPTURED_AT,
        "sha256": "45771207468e5180cab8425cfc2feae44932552b027d42ce4ae4fdb719a0c4dc",
    },
}


def snapshot_for(mint: str) -> dict[str, Any] | None:
    """The snapshot for a mint, if one was captured. Never fabricates a missing one."""
    for entry in SNAPSHOTS.values():
        if entry.get("mint") == mint:
            return entry
    return None


def stale_hours(entry: dict[str, Any]) -> float | None:
    try:
        from datetime import datetime, timezone

        dt = datetime.fromisoformat(str(entry.get("captured_at")).replace("Z", "+00:00"))
        return (datetime.now(timezone.utc) - dt).total_seconds() / 3600.0
    except Exception:  # noqa: BLE001
        return None


def snapshot_age_note(entry: dict[str, Any]) -> str:
    hours = stale_hours(entry)
    if hours is None:
        return "snapshot of unknown age"
    return f"snapshot captured {hours:.1f} h ago — the market has moved since"
