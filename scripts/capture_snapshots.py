"""
Capture the calibrated snapshots used when the live network is unavailable.

This is the one script that produces `services/snapshots.py` entries, so a snapshot is never
hand-typed fiction: it is a real fetch, with the digest kept. Run it against live endpoints through
the proxy pool while the network is healthy, and commit the result.

Run:  python scripts/capture_snapshots.py
"""
from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.services.coingecko import CoinGeckoClient, read_token  # noqa: E402

# The mints the offline demo path relies on.
TARGETS = {
    "JUP": "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN",
    "BONK": "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263",
}


def main() -> int:
    client = CoinGeckoClient()
    captured_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    entries: dict[str, dict] = {}
    for symbol, mint in TARGETS.items():
        ans = client.token_info(mint)
        if not ans.result.ok:
            print(f"[skip] {symbol}: token_info failed ({ans.result.error})", file=sys.stderr)
            continue
        info = read_token(ans.result.json())
        entries[f"token:{symbol}"] = {
            "mint": mint,
            "symbol": info.get("symbol") or symbol,
            "name": info.get("name"),
            "decimals": info.get("decimals"),
            "captured_at": captured_at,
            "sha256": hashlib.sha256(ans.result.body).hexdigest(),
        }
        print(f"[ok] {symbol}: {info.get('symbol')} · {len(ans.result.body)} bytes")

    out = ROOT / "docs" / "snapshots-captured.json"
    out.write_text(json.dumps(entries, indent=2), encoding="utf-8")
    print(f"\nwrote {out}")
    print("Paste these entries into backend/app/services/snapshots.py SNAPSHOTS when you want the")
    print("offline path to use fresh numbers. The file is a record of the capture, not read at runtime.")
    return 0 if entries else 1


if __name__ == "__main__":
    raise SystemExit(main())
