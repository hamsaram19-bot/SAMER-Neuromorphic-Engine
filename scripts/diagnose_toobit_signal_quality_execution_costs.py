#!/usr/bin/env python3
"""Read-only signal-quality and execution-cost diagnostics for TRX/XAU."""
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
from samer.neuromorphic.toobit_execution_cost_diagnostics import (
    evaluate_toobit_execution_costs,
)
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
    report = validate_asset_rows(
        rows, asset=asset, expected_last_open_time_ms=expected_last,
        expected_symbol=symbol,
    )
    age_minutes = (
        server_time_ms - (report.last_open_time_ms + INTERVAL_MS[INTERVAL])
    ) / 60_000
    if age_minutes < 0 or age_minutes >= 30:
        raise ValueError("latest completed candle is more than 30 minutes stale")

    # Public market-data endpoint only. No account-specific/private API calls.
    funding = exchange.funding_history(symbol, limit=1000)
    records = replay_candles_shadow(report.candles, config=ReplayConfig())
    diagnostics = evaluate_toobit_execution_costs(
        report.candles, records, funding,
        horizons=(1, 2, 4, 8), delays=(0, 1), fee_tier="VIP0",
    )
    first_open = report.first_open_time_ms
    last_close = report.last_open_time_ms + INTERVAL_MS[INTERVAL]
    oldest_funding = diagnostics["funding_feed_oldest_settlement_ms"]
    newest_funding = diagnostics["funding_feed_newest_settlement_ms"]
    diagnostics["funding_feed_coverage"] = {
        "dataset_first_open_time_ms": first_open,
        "dataset_last_close_time_ms": last_close,
        "oldest_settlement_ms": oldest_funding,
        "newest_settlement_ms": newest_funding,
        "oldest_event_reaches_dataset_start": (
            oldest_funding is not None and oldest_funding <= first_open + 2 * INTERVAL_MS[INTERVAL]
        ),
        "warning": (
            None if oldest_funding is not None and oldest_funding <= first_open + 2 * INTERVAL_MS[INTERVAL]
            else "Funding history may not cover the earliest part of the OHLCV window; interpret funding-adjusted results as partial."
        ),
    }
    return {
        "status": "passed",
        "symbol": symbol,
        "interval": INTERVAL,
        "candles": len(report.candles),
        "first_open_time_ms": first_open,
        "last_open_time_ms": report.last_open_time_ms,
        "latest_completed_candle_age_minutes": round(age_minutes, 2),
        "funding_records_received": len(funding),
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
        "mode": "read_only_signal_quality_and_execution_cost_diagnostics",
        "dataset_role": "previously_reviewed_rolling_30_day_history_not_prospective_holdout",
        "ohlcv_source": "Toobit public USDT-M 15m candles in Supabase",
        "funding_source": "Toobit public settled funding history endpoint",
        "server_time_ms": server_time,
        "target_candles_per_asset": TARGET_CANDLES,
        "fee_tier_assumption": "VIP0_public_schedule_not_account_verified",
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
            summary["assets"][asset] = evaluate_asset(db, exchange, asset, server_time, contract)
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
