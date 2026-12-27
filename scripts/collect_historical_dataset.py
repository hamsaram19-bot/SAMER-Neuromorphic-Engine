#!/usr/bin/env python3
"""Collect six calendar months of closed 15m Toobit USDT-M candles."""
from __future__ import annotations

import argparse
import calendar
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

# Allow direct execution from the repository root without requiring installation.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from samer.exchange.toobit import ToobitAPIError, ToobitReadOnlyClient
from samer.market.historical_collector import collect_and_archive
from samer.market.historical_data import INTERVAL_MS

ASSETS = ("BTC", "ETH", "SOL", "XAU", "TRX")


def subtract_calendar_months(timestamp_ms: int, months: int) -> int:
    current = datetime.fromtimestamp(timestamp_ms / 1000, tz=timezone.utc)
    month_index = current.year * 12 + current.month - 1 - months
    year, month_zero = divmod(month_index, 12)
    month = month_zero + 1
    day = min(current.day, calendar.monthrange(year, month)[1])
    shifted = current.replace(year=year, month=month, day=day)
    return int(shifted.timestamp() * 1000)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--months", type=int, default=6)
    parser.add_argument("--interval", choices=tuple(INTERVAL_MS), default="15m")
    parser.add_argument("--output", type=Path, default=Path("artifacts/historical"))
    args = parser.parse_args()
    if not 1 <= args.months <= 24:
        parser.error("--months must be between 1 and 24")

    client = ToobitReadOnlyClient(timeout=20.0)
    server_time = client.server_time()
    step = INTERVAL_MS[args.interval]
    end_time = (server_time // step) * step - step  # last fully closed candle
    start_time = subtract_calendar_months(end_time, args.months)
    start_time = (start_time // step) * step
    contracts = client.eligible_contracts()

    summary: dict[str, object] = {
        "source": "Toobit public USDT-M klines",
        "interval": args.interval,
        "months": args.months,
        "server_time_ms": server_time,
        "requested_start_time_ms": start_time,
        "requested_end_time_ms": end_time,
        "assets": {},
    }
    collected_count = 0
    for asset in ASSETS:
        contract = contracts.get(asset)
        if not contract or not contract.get("symbol"):
            summary["assets"][asset] = {
                "status": "unavailable",
                "reason": "No active linear USDT-M contract verified in exchangeInfo",
            }
            continue
        try:
            probe_end = min(start_time + step * 999, end_time)
            probe_page = client.klines(
                asset, args.interval, start_time=start_time,
                end_time=probe_end, limit=1000,
            )
            probe_times = [
                int(row[0]) for row in probe_page
                if isinstance(row, (list, tuple)) and row
                and start_time <= int(row[0]) <= probe_end
            ]
            manifest = collect_and_archive(
                client, asset=asset, interval=args.interval,
                start_time_ms=start_time, end_time_ms=end_time,
                destination=args.output / f"{asset.lower()}_{args.interval}_{args.months}mo",
                retrieved_at_ms=server_time, page_limit=1000,
            )
            summary["assets"][asset] = {
                "status": "complete" if manifest["missing_candle_count"] == 0 else "partial",
                "symbol": manifest["symbol"],
                "candles": manifest["candle_count"],
                "expected_candles": manifest["expected_candle_count"],
                "missing_candles": manifest["missing_candle_count"],
                "coverage_ppm": manifest["coverage_ppm"],
                "oldest_window_probe": {
                    "requested_start_time_ms": start_time,
                    "requested_end_time_ms": probe_end,
                    "returned": len(probe_times),
                    "first_open_time_ms": min(probe_times) if probe_times else None,
                    "last_open_time_ms": max(probe_times) if probe_times else None,
                },
                "gaps": len(manifest["gaps"]),
                "sha256": manifest["sha256"],
                "manifest": f"{asset.lower()}_{args.interval}_{args.months}mo.manifest.json",
            }
            collected_count += 1
        except (ToobitAPIError, ValueError, OSError) as exc:
            summary["assets"][asset] = {
                "status": "failed",
                "reason": str(exc),
            }

    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "collection-summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0 if collected_count else 1


if __name__ == "__main__":
    sys.exit(main())
