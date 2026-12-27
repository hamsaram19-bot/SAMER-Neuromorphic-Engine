#!/usr/bin/env python3
"""Evaluate the verified six-month Binance Vision dataset; research only."""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from samer.market.binance_dataset import load_binance_15m_dataset
from samer.neuromorphic.candle_walk_forward import evaluate_candle_walk_forward
from samer.neuromorphic.walk_forward import WalkForwardConfig
from samer.neuromorphic.replay import ReplayConfig

ASSETS = ("BTC", "ETH", "SOL", "TRX", "XAU")
COST_SCENARIOS_BPS = (Decimal("0"), Decimal("5"), Decimal("10"), Decimal("20"))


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
    parser.add_argument("--output", type=Path, default=Path("artifacts/binance_walk_forward"))
    parser.add_argument("--warmup-bars", type=int, default=96)
    parser.add_argument("--test-window-bars", type=int, default=672)
    args = parser.parse_args()
    if args.warmup_bars <= 0 or args.test_window_bars <= 0:
        parser.error("warmup and test window must be positive")

    args.output.mkdir(parents=True, exist_ok=True)
    summary = {
        "source": "BINANCE_VISION_OFFICIAL_PUBLIC_DATA",
        "venue": "BINANCE",
        "market": "USDⓈ-M Futures",
        "interval": "15m",
        "evaluation": "shadow_only_one_next_candle_close_to_close",
        "warmup_bars": args.warmup_bars,
        "test_window_bars": args.test_window_bars,
        "cost_scenarios_round_trip_bps": [str(item) for item in COST_SCENARIOS_BPS],
        "assets": {},
    }
    for asset in ASSETS:
        candles = load_binance_15m_dataset(args.data_dir, asset)
        scenarios = {}
        for cost in COST_SCENARIOS_BPS:
            report = evaluate_candle_walk_forward(
                candles,
                config=WalkForwardConfig(
                    warmup_bars=args.warmup_bars,
                    test_window_bars=args.test_window_bars,
                    round_trip_cost_bps=cost,
                    replay=ReplayConfig(),
                ),
            )
            scenarios[str(cost)] = encode(report)
        summary["assets"][asset] = {
            "symbol": candles[0].symbol,
            "candles": len(candles),
            "first_open_time_ms": candles[0].open_time_ms,
            "last_open_time_ms": candles[-1].open_time_ms,
            "scenarios": scenarios,
        }
    output_path = args.output / "walk-forward-report.json"
    output_path.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
