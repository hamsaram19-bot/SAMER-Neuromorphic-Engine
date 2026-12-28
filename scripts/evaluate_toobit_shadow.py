#!/usr/bin/env python3
"""Read-only Toobit OHLCV shadow benchmark; never submits orders or writes data."""
from __future__ import annotations

import json
import os
import sys
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from samer.exchange.toobit import ToobitReadOnlyClient
from samer.neuromorphic.candle_benchmark import (
    build_benchmark_observations, score_observations,
    score_observations_by_regime, assess_regime_robustness,
)
from samer.neuromorphic.candle_replay import replay_candles_shadow
from samer.neuromorphic.replay import ReplayConfig
from samer.neuromorphic.candle_walk_forward import evaluate_candle_walk_forward
from samer.neuromorphic.candle_diagnostics import (\n    evaluate_predeclared_sensitivity, evaluate_score_threshold_walk_forward,\n)
from samer.neuromorphic.walk_forward import WalkForwardConfig
from scripts.validate_toobit_dataset import (
    ASSETS, INTERVAL, TARGET_CANDLES, SupabaseReadOnly,
    last_closed_open_time, validate_asset_rows,
)
from samer.market.historical_data import INTERVAL_MS

COST_SCENARIOS_BPS = (Decimal("0"), Decimal("2"), Decimal("5"))


def evaluate_asset(db, asset: str, server_time_ms: int, expected_symbol: str) -> dict:
    rows = db.recent_window(asset)
    if len(rows) != TARGET_CANDLES:
        raise ValueError(f"expected {TARGET_CANDLES} recent candles, received {len(rows)}")
    latest_open = max(int(row["open_time_ms"]) for row in rows)
    latest_closed_open = last_closed_open_time(server_time_ms)
    if latest_open > latest_closed_open:
        raise ValueError("database contains a candle newer than the latest fully closed Toobit candle")
    age_minutes = (
        server_time_ms - (latest_open + INTERVAL_MS[INTERVAL])
    ) / 60_000
    # The collector and this hourly benchmark are separate scheduled workflows.
    # Allow one delayed 15m collector cycle, but reject older or future data.
    if age_minutes < 0 or age_minutes >= 30:
        raise ValueError("latest completed candle is more than 30 minutes stale")
    report = validate_asset_rows(
        rows, asset=asset, expected_last_open_time_ms=latest_open,
        expected_symbol=expected_symbol,
    )
    records = replay_candles_shadow(report.candles, config=ReplayConfig())
    model_obs, baseline_obs = build_benchmark_observations(report.candles, records)
    scenarios = {}
    for cost in COST_SCENARIOS_BPS:
        scenarios[str(cost)] = {
            "neuromorphic": score_observations(model_obs, round_trip_cost_bps=cost),
            "previous_candle_momentum_baseline": score_observations(
                baseline_obs, round_trip_cost_bps=cost,
            ),
        }

    regime_cost_sensitivity = {}
    for cost in COST_SCENARIOS_BPS:
        by_regime = score_observations_by_regime(
            model_obs, baseline_obs, round_trip_cost_bps=cost,
        )
        for regime, metrics in by_regime.items():
            regime_cost_sensitivity.setdefault(regime, {})[str(cost)] = metrics

    walk = evaluate_candle_walk_forward(
        report.candles,
        config=WalkForwardConfig(
            warmup_bars=32, test_window_bars=96,
            round_trip_cost_bps=Decimal("2"), replay=ReplayConfig(),
        ),
    )
    regime_counts = defaultdict(int)
    for record in records:
        regime_counts[record.regime.label] += 1
    return {
        "status": "passed",
        "symbol": report.symbol,
        "interval": INTERVAL,
        "candles": len(report.candles),
        "latest_completed_candle_age_minutes": round(age_minutes, 2),
        "warmup_bars": 32,
        "evaluated_bars": TARGET_CANDLES - 33,
        "neuromorphic_candidate_count": len(model_obs),
        "momentum_baseline_candidate_count": len(baseline_obs),
        "regime_counts_including_warmup": dict(sorted(regime_counts.items())),
        "cost_sensitivity_bps": scenarios,
        "by_regime_cost_sensitivity_bps": regime_cost_sensitivity,
        "regime_shadow_assessment": assess_regime_robustness(
            regime_cost_sensitivity, min_observations=30,
        ),
        "regime_assessment_policy": {
            "minimum_model_observations": 30,
            "positive_threshold": "total_net_bps > 0",
            "robustness_cost_scenarios_bps": [2, 5],
            "purpose": "research prioritization only; no trade gating or execution",
        },
        "targeted_walk_forward_sensitivity": (
            evaluate_predeclared_sensitivity(
                report.candles,
                costs_bps=(Decimal("2"), Decimal("5")),
                warmup_bars=32,
                test_window_bars=96,
            )
            if asset in {"TRX", "XAU"} else None
        ),
        "score_threshold_walk_forward": (
            evaluate_score_threshold_walk_forward(
                report.candles,
                costs_bps=(Decimal("2"), Decimal("5")),
                thresholds=(
                    Decimal("0.25"), Decimal("0.65"), Decimal("0.70"),
                    Decimal("0.80"), Decimal("0.90"), Decimal("1.00"),
                ),
                warmup_bars=32,
                test_window_bars=96,
                minimum_confidence=Decimal("0.5"),
            )
            if asset in {"TRX", "XAU"} else None
        ),
        "walk_forward_2bps": {
            "holding_period": walk.holding_period,
            "metrics": {
                "observations": walk.metrics.observations,
                "candidates": walk.metrics.candidates,
                "candidate_rate": str(walk.metrics.candidate_rate),
                "win_rate_after_cost": (
                    str(walk.metrics.win_rate) if walk.metrics.win_rate is not None else None
                ),
                "average_gross_bps": (
                    str(walk.metrics.average_gross_bps)
                    if walk.metrics.average_gross_bps is not None else None
                ),
                "average_net_bps": (
                    str(walk.metrics.average_net_bps)
                    if walk.metrics.average_net_bps is not None else None
                ),
                "total_net_bps": str(walk.metrics.total_net_bps),
                "max_drawdown_bps": str(walk.metrics.max_drawdown_bps),
            },
            "folds": [{
                "fold": fold.fold_index,
                "first_test_open_time_ms": fold.first_test_timestamp_ms,
                "last_test_open_time_ms": fold.last_test_timestamp_ms,
                "observations": fold.metrics.observations,
                "candidates": fold.metrics.candidates,
                "total_net_bps": str(fold.metrics.total_net_bps),
            } for fold in walk.folds],
            "by_regime": [{
                "regime": label,
                "observations": metrics.observations,
                "candidates": metrics.candidates,
                "win_rate_after_cost": (
                    str(metrics.win_rate) if metrics.win_rate is not None else None
                ),
                "total_net_bps": str(metrics.total_net_bps),
            } for label, metrics in walk.by_regime],
        },
        "limitations": [
            "Research-only close-to-close labels; not executable fills or evidence of profitability.",
            "The baseline is previous-candle momentum, not an optimized competitor.",
            "0/2/5 bps are sensitivity assumptions, not verified Toobit fees or slippage.",
            "Funding, spread, market impact, latency, liquidation and portfolio exposure are excluded.",
            "No parameter fitting, model training, promotion or live execution occurs.",
            "OHLCV-only input contains no order-book observations.",
        ],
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
        "mode": "read_only_ohlcv_shadow_benchmark",
        "source": "Toobit public USDT-M 15m candles in Supabase",
        "server_time_ms": server_time,
        "target_candles_per_asset": TARGET_CANDLES,
        "assets": {},
        "orders_submitted": False,
        "database_modified": False,
        "model_promoted": False,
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
