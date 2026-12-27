#!/usr/bin/env python3
"""Evaluate the frozen multi-timeframe + OHLCV flow-proxy signal."""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from samer.market.binance_dataset import load_binance_15m_dataset
from samer.neuromorphic.multiframe_config import MultiFrameConfig
from samer.neuromorphic.multiframe_walk_forward import evaluate_multiframe_walk_forward

ASSETS = ("BTC", "ETH", "SOL", "TRX", "XAU")
COSTS_BPS = (Decimal("5"), Decimal("10"), Decimal("20"))


def encode(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, tuple):
        return [encode(item) for item in value]
    if isinstance(value, dict):
        return {key: encode(item) for key, item in value.items()}
    if hasattr(value, "__dataclass_fields__"):
        return encode(asdict(value))
    return value


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, default=Path("artifacts/binance_vision_historical"))
    parser.add_argument("--output", type=Path, default=Path("artifacts/multiframe_flow_proxy"))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)

    signal = MultiFrameConfig()
    signal.validate()
    results = {}
    dataset = {}
    for asset in ASSETS:
        candles = load_binance_15m_dataset(args.data_dir, asset)
        dataset[asset] = {
            "symbol": candles[0].symbol,
            "candles": len(candles),
            "first_open_time_ms": candles[0].open_time_ms,
            "last_open_time_ms": candles[-1].open_time_ms,
        }
        results[asset] = {}
        for cost in COSTS_BPS:
            report = evaluate_multiframe_walk_forward(
                candles,
                round_trip_cost_bps=cost,
                warmup_bars=96,
                test_window_bars=672,
                signal=signal,
            )
            results[asset][str(cost)] = encode(report)

    output = {
        "source": "BINANCE_VISION_OFFICIAL_PUBLIC_DATA",
        "venue": "BINANCE",
        "market": "USDⓈ-M Futures",
        "interval": "15m",
        "mode": "SHADOW_RESEARCH_ONLY",
        "signal": encode(signal),
        "signal_design": {
            "timeframes": ["15m", "1h", "4h"],
            "higher_timeframes": "completed UTC-aligned aggregate candles only",
            "flow_features": [
                "close_location_value_times_quote_turnover",
                "rolling_signed_turnover_pressure_proxy",
                "current_quote_turnover_vs_prior_32_candle_mean",
                "trade_count_intensity_context_when_available",
            ],
            "flow_proxy_is_not_true_aggressor_side_order_flow": True,
            "parameter_selection": "none; frozen predeclared configuration",
            "holding_period": "one next 15m close-to-close interval",
        },
        "dataset": dataset,
        "cost_scenarios_bps_round_trip": [str(item) for item in COSTS_BPS],
        "results": results,
        "live_execution_permitted": False,
        "limitations": [
            "Binance research archive, not Toobit data.",
            "OHLCV flow pressure is a candle-derived proxy, not buyer/seller aggressor trade delta.",
            "Close-to-close return is not an executable fill.",
            "No verified spread, slippage, latency, actual commissions, funding, leverage, SL/TP or portfolio aggregation.",
            "One next-15m candle holding interval.",
            "Frozen heuristic, no parameter fitting or claim of learned generalization.",
            "This dataset has been examined by prior research phases; the current signal has frozen parameters but this is not a pristine project-wide holdout.",
        ],
    }
    path = args.output / "multiframe-flow-proxy-report.json"
    path.write_text(json.dumps(output, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(output, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
