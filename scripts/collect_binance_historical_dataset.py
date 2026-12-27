#!/usr/bin/env python3
"""Collect six calendar months of Binance USDⓈ-M 15m candles for five assets."""
from __future__ import annotations

import argparse
import calendar
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from samer.exchange.binance_futures import (
    ASSETS, BinanceFuturesAPIError, BinanceUSDMReadOnlyClient,
)
from samer.market.binance_historical_collector import collect_binance_and_archive
from samer.market.historical_data import INTERVAL_MS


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
    parser.add_argument("--interval", choices=("15m",), default="15m")
    parser.add_argument("--output", type=Path, default=Path("artifacts/binance_historical"))
    args = parser.parse_args()
    if not 1 <= args.months <= 24:
        parser.error("--months must be between 1 and 24")

    client = BinanceUSDMReadOnlyClient(timeout=20.0)
    server_time = client.server_time()
    step = INTERVAL_MS[args.interval]
    end_time = (server_time // step) * step - step
    start_time = (subtract_calendar_months(end_time, args.months) // step) * step
    contracts = client.eligible_contracts()

    summary: dict[str, object] = {
        "source": "BINANCE_USDM_FUTURES_PUBLIC_KLINES",
        "interval": args.interval,
        "months": args.months,
        "server_time_ms": server_time,
        "requested_start_time_ms": start_time,
        "requested_end_time_ms": end_time,
        "assets": {},
    }
    collected = 0
    for index, asset in enumerate(ASSETS):
        contract = contracts.get(asset)
        if not contract:
            summary["assets"][asset] = {
                "status": "unavailable",
                "reason": "No currently trading expected USDT-margined contract type in exchangeInfo",
            }
            continue
        symbol = contract["symbol"]
        contract_type = contract["contractType"]
        try:
            # Small oldest-window probe makes historical listing/retention issues explicit.
            probe_end = min(start_time + step * 9, end_time)
            probe = client.klines(
                symbol, args.interval, start_time=start_time,
                end_time=probe_end, limit=10,
            )
            probe_times = [int(row[0]) for row in probe
                           if start_time <= int(row[0]) <= probe_end]
            time.sleep(0.15)
            manifest = collect_binance_and_archive(
                client, asset=asset, symbol=symbol, contract_type=contract_type,
                interval=args.interval, start_time_ms=start_time,
                end_time_ms=end_time,
                destination=args.output / f"{asset.lower()}_{args.interval}_{args.months}mo",
                retrieved_at_ms=server_time, page_limit=1500,
            )
            status = "complete" if manifest["missing_candle_count"] == 0 and not manifest["gaps"] else "partial"
            summary["assets"][asset] = {
                "status": status,
                "symbol": symbol,
                "contract_type": contract_type,
                "candles": manifest["candle_count"],
                "expected_candles": manifest["expected_candle_count"],
                "missing_candles": manifest["missing_candle_count"],
                "coverage_ppm": manifest["coverage_ppm"],
                "first_open_time_ms": manifest["first_open_time_ms"],
                "last_open_time_ms": manifest["last_open_time_ms"],
                "gaps": len(manifest["gaps"]),
                "oldest_window_probe": {
                    "requested_start_time_ms": start_time,
                    "requested_end_time_ms": probe_end,
                    "returned": len(probe_times),
                },
                "sha256": manifest["sha256"],
                "manifest": f"{asset.lower()}_{args.interval}_{args.months}mo.manifest.json",
            }
            collected += 1
        except (BinanceFuturesAPIError, ValueError, OSError) as exc:
            summary["assets"][asset] = {"status": "failed", "symbol": symbol, "reason": str(exc)}
        # Stay conservative with public API request pacing.
        time.sleep(0.2)

    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "collection-summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0 if collected else 1


if __name__ == "__main__":
    sys.exit(main())
