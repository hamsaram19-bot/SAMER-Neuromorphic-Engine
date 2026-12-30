#!/usr/bin/env python3
"""Read-only TRX/XAU trade-direction and excursion diagnostics; never writes data."""
from __future__ import annotations

import json
import os
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from samer.exchange.toobit import ToobitReadOnlyClient
from samer.market.historical_data import INTERVAL_MS
from samer.neuromorphic.candle_replay import replay_candles_shadow
from samer.neuromorphic.replay import ReplayConfig
from samer.neuromorphic.trade_excursion_diagnostics import (
    evaluate_trade_excursion_diagnostics,
)
from scripts.validate_toobit_dataset import (
    INTERVAL, SupabaseReadOnly, last_closed_open_time, validate_asset_rows,
)

ASSETS = ("TRX", "XAU")
TARGET_CANDLES = 2880


def evaluate_asset(db, asset: str, server_time_ms: int, expected_symbol: str) -> dict:
    rows = db.recent_window(asset)
    if len(rows) != TARGET_CANDLES:
        raise ValueError(f"expected {TARGET_CANDLES} recent candles, received {len(rows)}")
    expected_last = last_closed_open_time(server_time_ms)
    report = validate_asset_rows(
        rows, asset=asset, expected_last_open_time_ms=expected_last,
        expected_symbol=expected_symbol,
    )
    age_minutes = (
        server_time_ms - (report.last_open_time_ms + INTERVAL_MS[INTERVAL])
    ) / 60_000
    if age_minutes < 0 or age_minutes >= 30:
        raise ValueError("latest completed candle is more than 30 minutes stale")
    records = replay_candles_shadow(report.candles, config=ReplayConfig())
    diagnostics = evaluate_trade_excursion_diagnostics(
        report.candles,
        records,
        horizons=(1, 2, 4, 8),
        delays=(0, 1),
        costs_bps=(Decimal("2"), Decimal("5")),
    )
    return {
        "status": "passed",
        "symbol": report.symbol,
        "interval": INTERVAL,
        "candles": len(report.candles),
        "first_open_time_ms": report.first_open_time_ms,
        "last_open_time_ms": report.last_open_time_ms,
        "latest_completed_candle_age_minutes": round(age_minutes, 2),
        "diagnostics": diagnostics,
        "orders_submitted": False,
        "database_modified": False,
    }


def main() -> int:
    url = os.environ.get("SUPABASE_URL", "").strip()
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    if not url.startswith("https://") or not key:
        raise SystemExit("Missing SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY")
    exchange = ToobitReadOnlyClient(timeout=20)
    server_time = exchange.server_time()
    contracts = exchange.eligible_contracts()
    db = SupabaseReadOnly(url, key)
    summary = {
        "status": "passed",
        "mode": "read_only_historical_trade_excursion_diagnostics",
        "dataset_role": "previously_reviewed_rolling_30_day_history_not_prospective_holdout",
        "source": "Toobit public USDT-M 15m candles in Supabase",
        "server_time_ms": server_time,
        "target_candles_per_asset": TARGET_CANDLES,
        "assets": {},
        "orders_submitted": False,
        "database_modified": False,
        "model_promoted": False,
        "production_settings_changed": False,
    }
    for asset in ASSETS:
        try:
            contract = contracts.get(asset) if isinstance(contracts, dict) else None
            symbol = contract.get("symbol") if isinstance(contract, dict) else None
            if not isinstance(symbol, str) or not symbol.endswith("-SWAP-USDT"):
                raise ValueError("active linear USDT-M contract metadata is required")
            summary["assets"][asset] = evaluate_asset(db, asset, server_time, symbol)
        except Exception as exc:
            summary["status"] = "failed"
            summary["assets"][asset] = {
                "status": "failed",
                "error_type": type(exc).__name__,
                "message": str(exc)[:240],
                "orders_submitted": False,
                "database_modified": False,
            }
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0 if summary["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
