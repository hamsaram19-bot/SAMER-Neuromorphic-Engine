#!/usr/bin/env python3
"""Probe Toobit's distinct mark/index historical price series for the oldest requested window."""
from __future__ import annotations

import calendar
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from samer.exchange.toobit import ToobitAPIError, ToobitReadOnlyClient

ASSETS = ("BTC", "ETH", "SOL", "XAU", "TRX")
STEP_MS = 15 * 60 * 1000
PROBE_DAYS = 10


def subtract_calendar_months(timestamp_ms: int, months: int) -> int:
    current = datetime.fromtimestamp(timestamp_ms / 1000, tz=timezone.utc)
    month_index = current.year * 12 + current.month - 1 - months
    year, month_zero = divmod(month_index, 12)
    day = min(current.day, calendar.monthrange(year, month_zero + 1)[1])
    shifted = current.replace(year=year, month=month_zero + 1, day=day)
    return int(shifted.timestamp() * 1000)


def summarize(rows: list[dict], time_field: str) -> dict:
    timestamps = sorted(
        int(row[time_field]) for row in rows
        if time_field in row and str(row[time_field]).isdigit()
    )
    return {
        "returned": len(rows),
        "first_time_ms": timestamps[0] if timestamps else None,
        "last_time_ms": timestamps[-1] if timestamps else None,
        "timestamp_field": time_field,
    }


def main() -> int:
    client = ToobitReadOnlyClient(timeout=20.0)
    server_time = client.server_time()
    requested_start = (subtract_calendar_months(server_time, 6) // STEP_MS) * STEP_MS
    requested_end = requested_start + PROBE_DAYS * 24 * 60 * 60 * 1000 - STEP_MS
    recent_end = (server_time // STEP_MS) * STEP_MS - STEP_MS
    recent_start = recent_end - PROBE_DAYS * 24 * 60 * 60 * 1000 + STEP_MS
    contracts = client.eligible_contracts()
    report: dict = {
        "source": "Toobit public mark-price and index-price kline endpoints",
        "interval": "15m",
        "probe_days": PROBE_DAYS,
        "server_time_ms": server_time,
        "oldest_requested_start_time_ms": requested_start,
        "oldest_requested_end_time_ms": requested_end,
        "recent_requested_start_time_ms": recent_start,
        "recent_requested_end_time_ms": recent_end,
        "assets": {},
    }
    for asset in ASSETS:
        contract = contracts.get(asset)
        if not contract:
            report["assets"][asset] = {"status": "unavailable", "reason": "No active verified linear USDT-M contract"}
            continue
        entry = {"contract_symbol": contract.get("symbol"), "index_symbol": contract.get("index")}
        for source, method, field in (
            ("mark_price", client.mark_price_klines, "time"),
            ("index_price", client.index_price_klines, "t"),
        ):
            for window, start_ms, end_ms in (
                ("oldest_window", requested_start, requested_end),
                ("recent_window", recent_start, recent_end),
            ):
                try:
                    rows = method(
                        asset, "15m", from_time=start_ms,
                        to_time=end_ms, limit=2000,
                    )
                    entry.setdefault(source, {})[window] = summarize(rows, field)
                    entry[source][window]["status"] = "available" if rows else "empty"
                except (ToobitAPIError, ValueError, KeyError) as exc:
                    entry.setdefault(source, {})[window] = {"status": "failed", "reason": str(exc)}
        report["assets"][asset] = entry
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
