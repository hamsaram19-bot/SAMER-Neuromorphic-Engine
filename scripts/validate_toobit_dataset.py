#!/usr/bin/env python3
"""Read-only quality gate and OHLCV shadow-dataset preparation for Toobit."""
from __future__ import annotations

import json
import os
import sys
from collections import Counter
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from samer.exchange.toobit import ToobitReadOnlyClient
from samer.market.historical_data import INTERVAL_MS, validate_klines
from samer.neuromorphic.candle_replay import replay_candles_shadow
from samer.neuromorphic.replay import ReplayConfig

ASSETS = ("BTC", "ETH", "SOL", "TRX", "XAU")
INTERVAL = "15m"
TARGET_CANDLES = 2880
PAGE_SIZE = 1000
TABLE = "toobit_ohlcv"
SELECT = "asset,symbol,interval,open_time_ms,open,high,low,close,volume,quote_volume,trades"


def last_closed_open_time(server_time_ms: int) -> int:
    step = INTERVAL_MS[INTERVAL]
    return (server_time_ms // step) * step - step


def database_rows_to_klines(rows: list[dict], asset: str) -> list[list]:
    """Convert stored rows to the same field layout consumed by validate_klines."""
    output = []
    for row in rows:
        if row.get("asset") != asset or row.get("interval") != INTERVAL:
            raise ValueError("database page contains a mismatched asset or interval")
        output.append([
            row.get("open_time_ms"), row.get("open"), row.get("high"),
            row.get("low"), row.get("close"), row.get("volume"), None,
            row.get("quote_volume"), row.get("trades"),
        ])
    return output


def validate_asset_rows(
    rows: list[dict], *, asset: str, expected_last_open_time_ms: int,
    expected_symbol: str | None = None,
):
    """Require the exact recent 30-day window; gaps are never filled."""
    if len(rows) != TARGET_CANDLES:
        raise ValueError(f"expected {TARGET_CANDLES} recent candles, received {len(rows)}")
    symbols = {row.get("symbol") for row in rows}
    if len(symbols) != 1 or not all(isinstance(s, str) and s.endswith("-SWAP-USDT") for s in symbols):
        raise ValueError("one linear USDT-M symbol is required")
    if expected_symbol is not None and symbols != {expected_symbol}:
        raise ValueError("stored symbol does not match active Toobit contract metadata")
    if any(row.get("interval") != INTERVAL for row in rows):
        raise ValueError("unexpected candle interval")
    klines = database_rows_to_klines(rows, asset)
    report = validate_klines(
        klines, asset=asset, symbol=next(iter(symbols)), interval=INTERVAL,
    )
    step = INTERVAL_MS[INTERVAL]
    expected_first = expected_last_open_time_ms - (TARGET_CANDLES - 1) * step
    if report.gaps:
        raise ValueError(f"dataset contains {len(report.gaps)} internal gap(s)")
    if report.first_open_time_ms != expected_first:
        raise ValueError("dataset does not begin at the exact 30-day window boundary")
    if report.last_open_time_ms != expected_last_open_time_ms:
        raise ValueError("dataset does not end at the latest fully closed Toobit candle")
    return report


class SupabaseReadOnly:
    def __init__(self, url: str, key: str, timeout: int = 30):
        self.base = url.rstrip("/") + "/rest/v1/" + TABLE
        self.key = key
        self.timeout = timeout

    def page(self, asset: str, start: int, end: int) -> list[dict]:
        query = urlencode({
            "select": SELECT,
            "asset": f"eq.{asset}",
            "interval": f"eq.{INTERVAL}",
            "order": "open_time_ms.desc",
        })
        request = Request(
            self.base + "?" + query,
            headers={
                "apikey": self.key,
                "Authorization": "Bearer " + self.key,
                "Accept": "application/json",
                "Range-Unit": "items",
                "Range": f"{start}-{end}",
            },
            method="GET",
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                payload = response.read()
                result = json.loads(payload.decode()) if payload else []
        except HTTPError as exc:
            raise RuntimeError(f"Supabase read failed with HTTP {exc.code}") from None
        except (URLError, TimeoutError, json.JSONDecodeError):
            raise RuntimeError("Supabase read failed or returned invalid JSON") from None
        if not isinstance(result, list):
            raise RuntimeError("Supabase returned an invalid row collection")
        return result

    def recent_window(self, asset: str) -> list[dict]:
        rows: list[dict] = []
        for start in range(0, TARGET_CANDLES, PAGE_SIZE):
            requested = min(PAGE_SIZE, TARGET_CANDLES - start)
            page = self.page(asset, start, start + requested - 1)
            rows.extend(page)
            if len(page) < requested:
                break
        rows.sort(key=lambda row: int(row["open_time_ms"]))
        return rows


def validate_latest_candle_freshness(rows: list[dict], server_time_ms: int) -> float:
    """Check freshness before window length/boundary checks to report the primary failure."""
    if not rows:
        raise ValueError("latest completed candle is missing; no recent candles were returned")
    try:
        latest_open_time_ms = int(rows[-1]["open_time_ms"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("latest completed candle timestamp is missing or invalid") from None
    age_minutes = (
        server_time_ms - (latest_open_time_ms + INTERVAL_MS[INTERVAL])
    ) / 60_000
    if age_minutes < 0 or age_minutes >= 15:
        raise ValueError("latest completed candle age is outside the expected 15-minute boundary")
    return round(age_minutes, 2)


def prepare_asset(
    db: SupabaseReadOnly, asset: str, server_time_ms: int, expected_symbol: str,
) -> dict:
    expected_last = last_closed_open_time(server_time_ms)
    rows = db.recent_window(asset)
    age_minutes = validate_latest_candle_freshness(rows, server_time_ms)
    report = validate_asset_rows(
        rows, asset=asset, expected_last_open_time_ms=expected_last,
        expected_symbol=expected_symbol,
    )
    replay = replay_candles_shadow(report.candles, config=ReplayConfig())
    regimes = Counter(record.regime.label for record in replay)
    valid = sum(1 for record in replay if record.regime.valid)
    return {
        "status": "passed",
        "asset": asset,
        "symbol": report.symbol,
        "interval": INTERVAL,
        "candle_count": len(report.candles),
        "first_open_time_ms": report.first_open_time_ms,
        "last_open_time_ms": report.last_open_time_ms,
        "gaps": len(report.gaps),
        "shadow_replay_records": len(replay),
        "valid_regime_records": valid,
        "regime_counts": dict(sorted(regimes.items())),
        "latest_completed_candle_age_minutes": round(age_minutes, 2),
        "orders_submitted": False,
        "database_modified": False,
    }


def main() -> int:
    url = os.environ.get("SUPABASE_URL", "").strip()
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    if not url.startswith("https://") or not key:
        raise SystemExit("Missing SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY")
    db = SupabaseReadOnly(url, key)
    exchange = ToobitReadOnlyClient(timeout=20)
    server_time = exchange.server_time()
    contracts = exchange.eligible_contracts()
    summary = {
        "source": "Supabase Toobit public USDT-M OHLCV",
        "interval": INTERVAL,
        "target_candles_per_asset": TARGET_CANDLES,
        "server_time_ms": server_time,
        "mode": "read_only_quality_gate_and_shadow_preparation",
        "assets": {},
    }
    failures = 0
    for asset in ASSETS:
        try:
            contract = contracts.get(asset) if isinstance(contracts, dict) else None
            symbol = contract.get("symbol") if isinstance(contract, dict) else None
            if not isinstance(symbol, str) or not symbol.endswith("-SWAP-USDT"):
                raise ValueError("active linear USDT-M contract metadata is required")
            summary["assets"][asset] = prepare_asset(db, asset, server_time, symbol)
        except Exception as exc:
            failures += 1
            summary["assets"][asset] = {
                "status": "failed",
                "error_type": type(exc).__name__,
                "message": str(exc)[:240],
                "orders_submitted": False,
                "database_modified": False,
            }
    summary["status"] = "passed" if failures == 0 else "failed"
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
