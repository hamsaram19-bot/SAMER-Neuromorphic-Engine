"""Predeclared shadow-only sensitivity diagnostics for weak OHLCV assets."""
from __future__ import annotations

from decimal import Decimal
from typing import Iterable

from samer.market.historical_data import HistoricalCandle
from samer.neuromorphic.candle_walk_forward import evaluate_candle_walk_forward
from samer.neuromorphic.replay import ReplayConfig
from samer.neuromorphic.walk_forward import WalkForwardConfig


# Fixed before inspecting the targeted asset results. No search or fitting occurs.
PREDECLARED_VARIANTS = {
    "baseline": {"volume_surge_ratio": Decimal("1.2"), "candidate_threshold": Decimal("0.25")},
    "volume_relaxed_1_10": {"volume_surge_ratio": Decimal("1.1"), "candidate_threshold": Decimal("0.25")},
    "volume_strict_1_40": {"volume_surge_ratio": Decimal("1.4"), "candidate_threshold": Decimal("0.25")},
    "score_relaxed_0_20": {"volume_surge_ratio": Decimal("1.2"), "candidate_threshold": Decimal("0.20")},
    "score_strict_0_30": {"volume_surge_ratio": Decimal("1.2"), "candidate_threshold": Decimal("0.30")},
}
DEFAULT_COSTS_BPS = (Decimal("2"), Decimal("5"))


def _median(values: list[Decimal]) -> Decimal | None:
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / Decimal("2")


def _summarize(report) -> dict:
    fold_nets = [fold.metrics.total_net_bps for fold in report.folds]
    positive_folds = sum(value > 0 for value in fold_nets)
    metrics = report.metrics
    return {
        "observations": metrics.observations,
        "candidates": metrics.candidates,
        "candidate_rate": str(metrics.candidate_rate),
        "win_rate_after_cost": str(metrics.win_rate) if metrics.win_rate is not None else None,
        "average_gross_bps": str(metrics.average_gross_bps) if metrics.average_gross_bps is not None else None,
        "average_net_bps": str(metrics.average_net_bps) if metrics.average_net_bps is not None else None,
        "total_net_bps": str(metrics.total_net_bps),
        "max_drawdown_bps": str(metrics.max_drawdown_bps),
        "fold_count": len(fold_nets),
        "positive_fold_count": positive_folds,
        "positive_fold_ratio": str(Decimal(positive_folds) / Decimal(len(fold_nets))) if fold_nets else None,
        "median_fold_net_bps": str(_median(fold_nets)) if fold_nets else None,
        "folds": [{
            "fold": fold.fold_index,
            "first_test_open_time_ms": fold.first_test_timestamp_ms,
            "last_test_open_time_ms": fold.last_test_timestamp_ms,
            "observations": fold.metrics.observations,
            "candidates": fold.metrics.candidates,
            "total_net_bps": str(fold.metrics.total_net_bps),
        } for fold in report.folds],
    }


def evaluate_predeclared_sensitivity(
    candles: Iterable[HistoricalCandle],
    *,
    costs_bps: tuple[Decimal, ...] = DEFAULT_COSTS_BPS,
    warmup_bars: int = 32,
    test_window_bars: int = 96,
) -> dict:
    """Compare fixed, predeclared signal thresholds in chronological test folds.

    This is a sensitivity study, not parameter optimization: it does not select,
    persist, or promote a winning configuration. All reported windows are
    out-of-sample relative to their causal replay prefix, but the same 30-day
    history is reused to compare variants, so this is not an untouched holdout.
    """
    events = tuple(candles)
    if not events:
        raise ValueError("candles must not be empty")
    costs = tuple(Decimal(str(value)) for value in costs_bps)
    if not costs or any(not value.is_finite() or value < 0 for value in costs):
        raise ValueError("cost scenarios must be finite and non-negative")
    if warmup_bars <= 0 or test_window_bars <= 0:
        raise ValueError("walk-forward window sizes must be positive")

    results = {}
    for name, parameters in PREDECLARED_VARIANTS.items():
        replay = ReplayConfig(
            volume_surge_ratio=parameters["volume_surge_ratio"],
            candidate_threshold=parameters["candidate_threshold"],
        )
        cost_results = {}
        for cost in costs:
            report = evaluate_candle_walk_forward(
                events,
                config=WalkForwardConfig(
                    warmup_bars=warmup_bars,
                    test_window_bars=test_window_bars,
                    round_trip_cost_bps=cost,
                    replay=replay,
                ),
            )
            cost_results[str(cost)] = _summarize(report)
        results[name] = {
            "configuration": {key: str(value) for key, value in parameters.items()},
            "cost_sensitivity_bps": cost_results,
        }

    return {
        "status": "completed",
        "method": "predeclared_parameter_sensitivity_with_chronological_walk_forward",
        "warmup_bars": warmup_bars,
        "test_window_bars": test_window_bars,
        "cost_scenarios_bps": [str(value) for value in costs],
        "variants": results,
        "selection": "none; no winner is selected or promoted",
        "model_promotion": False,
        "execution_effect": "none_shadow_research_only",
        "limitations": [
            "The same 30-day Toobit sample is reused across variants; results are exploratory and are not an untouched holdout.",
            "One next-15m close-to-close interval; not executable fills.",
            "2/5 bps are sensitivity assumptions, not verified Toobit fees or slippage.",
            "Funding, spread, market impact, latency, liquidation and portfolio exposure are excluded.",
            "No parameter fitting, model training, persistence, promotion or live execution occurs.",
        ],
    }
