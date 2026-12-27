#!/usr/bin/env python3
"""Update persistent Toobit OHLCV archives using public read-only endpoints."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from samer.exchange.toobit import ToobitReadOnlyClient
from samer.market.incremental_toobit_archive import update_toobit_incremental_archive

ASSETS = ("BTC", "ETH", "SOL", "TRX", "XAU")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive-dir", type=Path, required=True,
                        help="must be a durable mounted directory, e.g. a Railway volume")
    parser.add_argument("--interval", choices=("1m", "5m", "15m", "30m", "1h"), default="15m")
    parser.add_argument("--bootstrap-candles", type=int, default=5760)
    parser.add_argument("--assets", default=",".join(ASSETS))
    args = parser.parse_args()
    assets = tuple(x.strip().upper() for x in args.assets.split(",") if x.strip())
    if not assets or len(set(assets)) != len(assets) or any(x not in ASSETS for x in assets):
        parser.error("assets must be a unique subset of " + ",".join(ASSETS))
    args.archive_dir.mkdir(parents=True, exist_ok=True)
    client = ToobitReadOnlyClient(timeout=15)
    server_time = client.server_time()
    results = {"source": "Toobit public USDT-M klines", "interval": args.interval,
               "server_time_ms": server_time, "credentials_used": False,
               "orders_submitted": False, "assets": {}}
    failures = 0
    for asset in assets:
        base = args.archive_dir / f"{asset.lower()}_{args.interval}_rolling"
        try:
            results["assets"][asset] = update_toobit_incremental_archive(
                client, asset=asset, interval=args.interval, archive_base=base,
                retrieved_at_ms=server_time, bootstrap_candles=args.bootstrap_candles,
            )
        except Exception as exc:
            failures += 1
            results["assets"][asset] = {"status": "failed", "error_type": type(exc).__name__,
                                        "message": str(exc)}
    results["finished_at"] = datetime.now(timezone.utc).isoformat()
    results["status"] = "completed" if failures == 0 else "partial_failure"
    output = args.archive_dir / "last-update-summary.json"
    output.write_text(json.dumps(results, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(results, indent=2, sort_keys=True))
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
