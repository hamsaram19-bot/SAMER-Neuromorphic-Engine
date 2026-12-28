#!/usr/bin/env python3
"""Read-only adaptive exit-policy simulation for the reviewed TRX/XAU history."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from samer.exchange.toobit import ToobitReadOnlyClient
from samer.market.historical_data import INTERVAL_MS
from samer.neuromorphic.candle_replay import replay_candles_shadow
from samer.neuromorphic.replay import ReplayConfig
from samer.neuromorphic.adaptive_exit_simulation import evaluate_adaptive_exit_policies
from scripts.validate_toobit_dataset import (
    INTERVAL, SupabaseReadOnly, last_closed_open_time, validate_asset_rows,
)

ASSETS = ("TRX", "XAU")
TARGET_CANDLES = 2880


def evaluate_asset(db, exchange, asset: str, server_time_ms: int, contract: dict) -> dict:
    symbol = contract.get("symbol")
    if not isinstance(symbol, str) or not symbol.endswith("-SWAP-USDT"):
        raise ValueError("active linear USDT-M contract metadata is required")
    rows = db.recent_window(asset)
    if len(rows) != TARGET_CANDLES:
        raise ValueError(f"expected {TARGET_CANDLES} recent candles, received {len(rows)}")
    expected_last = last_closed_open_time(server_time_ms)
    dataset = validate_asset_rows(
        rows, asset=asset, expected_last_open_time_ms=expected_last,
        expected_symbol=symbol,
    )
    age_minutes = (
        server_time_ms - (dataset.last_open_time_ms + INTERVAL_MS[INTERVAL])
    ) / 60_000
    if age_minutes < 0 or age_minutes >= 30:
        raise ValueError("latest completed candle is more than 30 minutes stale")

    funding = exchange.funding_history(symbol, limit=1000)
    replay = replay_candles_shadow(dataset.candles, config=ReplayConfig())
    report = evaluate_adaptive_exit_policies(dataset.candles, replay, funding)
    return {
        "status": "passed",
        "asset": asset,
        "symbol": symbol,
        "interval": INTERVAL,
        "candles": len(dataset.candles),
        "first_open_time_ms": dataset.first_open_time_ms,
        "last_open_time_ms": dataset.last_open_time_ms,
        "latest_completed_candle_age_minutes": round(age_minutes, 2),
        "funding_records_received": len(funding),
        "simulation": report,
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
    result = {
        "status": "passed",
        "mode": "read_only_adaptive_exit_policy_research",
        "dataset_role": "previously_reviewed_rolling_30_day_history_not_prospective_holdout",
        "data_sources": ["Toobit public USDT-M 15m OHLCV in Supabase", "Toobit public settled funding"],
        "server_time_ms": server_time,
        "assets": {},
        "orders_submitted": False,
        "database_modified": False,
        "model_promoted": False,
        "production_settings_changed": False,
    }
    for asset in ASSETS:
        try:
            contract = contracts.get(asset) if isinstance(contracts, dict) else None
            if not isinstance(contract, dict):
                raise ValueError("active linear USDT-M contract not found")
            result["assets"][asset] = evaluate_asset(db, exchange, asset, server_time, contract)
        except Exception as exc:
            result["status"] = "failed"
            result["assets"][asset] = {
                "status": "failed", "error_type": type(exc).__name__,
                "message": str(exc)[:240], "orders_submitted": False,
                "database_modified": False,
            }
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
