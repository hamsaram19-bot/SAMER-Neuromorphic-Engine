#!/usr/bin/env python3
"""Collect six calendar months of official Binance Vision USD-M daily 15m archives."""
from __future__ import annotations

import argparse
import calendar
import json
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from samer.market.binance_vision_archive import SYMBOLS, collect_daily_archives
from samer.market.dataset_archive import archive_report
from samer.market.historical_data import INTERVAL_MS, validate_klines

ASSETS = ("BTC", "ETH", "SOL", "TRX", "XAU")
STEP_MS = INTERVAL_MS["15m"]


def subtract_calendar_months(moment: datetime, months: int) -> datetime:
    month_index = moment.year * 12 + moment.month - 1 - months
    year, month_zero = divmod(month_index, 12)
    month = month_zero + 1
    day = min(moment.day, calendar.monthrange(year, month)[1])
    return moment.replace(year=year, month=month, day=day)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--months", type=int, default=6)
    parser.add_argument("--output", type=Path, default=Path("artifacts/binance_vision_historical"))
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    if not 1 <= args.months <= 24:
        parser.error("--months must be between 1 and 24")

    now = datetime.now(timezone.utc)
    now_ms = int(now.timestamp() * 1000)
    # Binance Vision daily files are published the following day. End at
    # yesterday's final closed 15m candle to avoid treating today's not-yet-
    # published archive as a historical data gap.
    collection_end = datetime.combine(
        now.date() - timedelta(days=1), time(23, 45), tzinfo=timezone.utc
    )
    end_ms = int(collection_end.timestamp() * 1000)
    start_moment = subtract_calendar_months(collection_end, args.months)
    start_ms = (int(start_moment.timestamp() * 1000) // STEP_MS) * STEP_MS
    start_day = datetime.fromtimestamp(start_ms / 1000, tz=timezone.utc).date()
    end_day = collection_end.date()
    retrieved_at_ms = now_ms

    args.output.mkdir(parents=True, exist_ok=True)
    summary: dict[str, object] = {
        "source": "BINANCE_VISION_OFFICIAL_PUBLIC_DATA",
        "venue": "BINANCE",
        "market": "USDⓈ-M Futures",
        "interval": "15m",
        "months": args.months,
        "requested_start_time_ms": start_ms,
        "requested_end_time_ms": end_ms,
        "retrieved_at_ms": retrieved_at_ms,
        "assets": {},
    }
    collected = 0
    for asset in ASSETS:
        try:
            batch = collect_daily_archives(asset, start_day, end_day, workers=args.workers)
            selected = sorted(
                (row for row in batch["rows"] if start_ms <= int(row[0]) <= end_ms),
                key=lambda row: int(row[0]),
            )
            if not selected:
                summary["assets"][asset] = {
                    "status":"empty", "symbol":SYMBOLS[asset],
                    "missing_days":len(batch["missing_days"]), "errors":batch["errors"],
                }
                continue
            report = validate_klines(
                selected, asset=asset, symbol=SYMBOLS[asset], interval="15m",
            )
            daily_files = batch["daily_files"]
            manifest = archive_report(
                report, args.output / f"{asset.lower()}_15m_{args.months}mo",
                source="binance_vision_usdm_daily_klines",
                retrieved_at_ms=retrieved_at_ms,
                requested_start_time_ms=start_ms,
                requested_end_time_ms=end_ms,
                source_metadata={
                    "venue":"BINANCE",
                    "market":"USDⓈ-M Futures",
                    "instrument_type":"USDⓈ-M contract",
                    "symbol":SYMBOLS[asset],
                    "interval":"15m",
                    "archive_host":"data.binance.vision",
                    "daily_archive_count":len(daily_files),
                    "daily_archives_missing":batch["missing_days"],
                    "daily_archive_errors":batch["errors"],
                    "daily_archive_sha256":[
                        {"date":item["date"],"sha256":item["archive_sha256"]}
                        for item in daily_files if item.get("archive_sha256")
                    ],
                },
            )
            complete = (
                manifest["missing_candle_count"] == 0
                and not manifest["gaps"]
                and not batch["missing_days"]
                and not batch["errors"]
            )
            summary["assets"][asset] = {
                "status":"complete" if complete else "partial",
                "symbol":SYMBOLS[asset],
                "candles":manifest["candle_count"],
                "expected_candles":manifest["expected_candle_count"],
                "missing_candles":manifest["missing_candle_count"],
                "coverage_ppm":manifest["coverage_ppm"],
                "first_open_time_ms":manifest["first_open_time_ms"],
                "last_open_time_ms":manifest["last_open_time_ms"],
                "gaps":len(manifest["gaps"]),
                "missing_archive_days":len(batch["missing_days"]),
                "archive_errors":len(batch["errors"]),
                "sha256":manifest["sha256"],
                "manifest":f"{asset.lower()}_15m_{args.months}mo.manifest.json",
            }
            collected += 1
        except (ValueError, OSError, RuntimeError) as exc:
            summary["assets"][asset] = {"status":"failed","symbol":SYMBOLS[asset],"reason":str(exc)}

    (args.output / "collection-summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0 if collected else 1


if __name__ == "__main__":
    sys.exit(main())
