#!/usr/bin/env python3
"""Calibrate OHLCV shadow parameters on 70%, then evaluate locked 30% holdout."""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from samer.market.binance_dataset import load_binance_15m_dataset
from samer.neuromorphic.calibration import calibrate_shared_config
from samer.neuromorphic.candle_walk_forward import evaluate_candle_walk_forward
from samer.neuromorphic.replay import ReplayConfig
from samer.neuromorphic.walk_forward import WalkForwardConfig

ASSETS = ("BTC", "ETH", "SOL", "TRX", "XAU")
HOLDOUT_COSTS_BPS = (Decimal("5"), Decimal("10"), Decimal("20"))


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


def evaluate_holdout(candles, *, replay, split, costs):
    reports = {}
    for cost in costs:
        report = evaluate_candle_walk_forward(
            candles,
            config=WalkForwardConfig(
                warmup_bars=split,
                test_window_bars=672,
                round_trip_cost_bps=cost,
                replay=replay,
            ),
        )
        reports[str(cost)] = encode(report)
    return reports


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, default=Path("artifacts/binance_vision_historical"))
    parser.add_argument("--output", type=Path, default=Path("artifacts/binance_signal_calibration"))
    parser.add_argument("--validation-fraction", type=Decimal, default=Decimal("0.70"))
    parser.add_argument("--validation-cost-bps", type=Decimal, default=Decimal("10"))
    args = parser.parse_args()
    if not Decimal("0.5") <= args.validation_fraction <= Decimal("0.85"):
        parser.error("validation fraction must be between 0.5 and 0.85")
    if not args.validation_cost_bps.is_finite() or args.validation_cost_bps < 0:
        parser.error("validation cost must be finite and non-negative")

    args.output.mkdir(parents=True, exist_ok=True)
    data = {asset: load_binance_15m_dataset(args.data_dir, asset) for asset in ASSETS}
    calibration = calibrate_shared_config(
        data,
        validation_fraction=args.validation_fraction,
        validation_cost_bps=args.validation_cost_bps,
        warmup_bars=96,
        test_window_bars=672,
    )
    selected = calibration.selected.candidate
    baseline = calibration.baseline.candidate
    holdout = {}
    splits = {}
    for asset, candles in data.items():
        split = int(Decimal(len(candles)) * args.validation_fraction)
        splits[asset] = split
        holdout[asset] = {
            "selected": evaluate_holdout(
                candles, replay=selected.replay, split=split, costs=HOLDOUT_COSTS_BPS,
            ),
            "baseline": evaluate_holdout(
                candles, replay=baseline.replay, split=split, costs=HOLDOUT_COSTS_BPS,
            ),
        }

    result = {
        "source": "BINANCE_VISION_OFFICIAL_PUBLIC_DATA",
        "venue": "BINANCE",
        "market": "USDⓈ-M Futures",
        "interval": "15m",
        "mode": "SHADOW_RESEARCH_ONLY",
        "selection_policy": "shared_config_maximizing_median_per_asset_validation_average_net_bps",
        "validation_fraction": str(args.validation_fraction),
        "validation_cost_bps": str(args.validation_cost_bps),
        "holdout_fraction": str(Decimal("1") - args.validation_fraction),
        "holdout_locked_until_selection_complete": True,
        "calibration": encode(calibration),
        "holdout": holdout,
        "holdout_start_indices": splits,
        "live_execution_permitted": False,
        "limitations": [
            "The 30% chronological holdout is not used for parameter selection.",
            "One next-15m close-to-close interval; not executable fills.",
            "No Toobit data, order book, spread, slippage, latency, funding, actual commissions, leverage or portfolio simulation.",
            "Volume confirms direction only when it exceeds a prior rolling baseline; it is not order-flow or aggressor-side data.",
            "A failed validation gate or negative holdout result is a no-go; no live settings are changed.",
            "Results are historical research and do not establish future profitability.",
        ],
    }
    output_path = args.output / "signal-calibration-report.json"
    output_path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
