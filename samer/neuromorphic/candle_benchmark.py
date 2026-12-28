"""Leakage-conscious OHLCV shadow benchmark and simple momentum baseline."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable


@dataclass(frozen=True)
class ScoredObservation:
    regime: str
    signal: int
    forward_return_bps: Decimal


def score_observations(
    observations: Iterable[ScoredObservation], *, round_trip_cost_bps: Decimal,
) -> dict:
    """Score directional signals against the next candle, charging explicit costs."""
    cost = Decimal(str(round_trip_cost_bps))
    if not cost.is_finite() or cost < 0:
        raise ValueError("round-trip cost must be finite and non-negative")
    items = tuple(observations)
    if any(item.signal not in (-1, 1) for item in items):
        raise ValueError("signals must be -1 or +1")
    if any(not item.forward_return_bps.is_finite() for item in items):
        raise ValueError("forward returns must be finite")
    net = [Decimal(item.signal) * item.forward_return_bps - cost for item in items]
    gross = [Decimal(item.signal) * item.forward_return_bps for item in items]
    wins = sum(value > 0 for value in net)
    equity = peak = drawdown = Decimal("0")
    for value in net:
        equity += value
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)
    count = len(items)
    return {
        "observations": count,
        "wins_after_cost": wins,
        "win_rate_after_cost": str(Decimal(wins) / count) if count else None,
        "directional_accuracy": str(
            Decimal(sum(value > 0 for value in gross)) / count
        ) if count else None,
        "average_gross_bps": str(sum(gross, Decimal("0")) / count) if count else None,
        "average_net_bps": str(sum(net, Decimal("0")) / count) if count else None,
        "total_net_bps": str(sum(net, Decimal("0"))),
        "max_drawdown_bps": str(drawdown),
    }


def build_benchmark_observations(candles, records):
    """Build causal model and previous-candle momentum observations.

    At candle t, both signals use only data available through t. Outcome is the
    t-to-t+1 close return. The first 32 candles are warm-up only.
    """
    if len(candles) != len(records):
        raise ValueError("candle and replay record lengths must match")
    model = []
    momentum = []
    for index in range(32, len(candles) - 1):
        current, following = candles[index], candles[index + 1]
        previous = candles[index - 1]
        if current.close <= 0 or previous.close <= 0:
            raise ValueError("close prices must be positive")
        forward = (following.close - current.close) / current.close * Decimal("10000")
        prior_return = current.close - previous.close
        if prior_return != 0:
            momentum.append(ScoredObservation(
                records[index].regime.label,
                1 if prior_return > 0 else -1,
                forward,
            ))
        record = records[index]
        if record.gate.phase == "CANDIDATE" and record.fusion.score != 0:
            model.append(ScoredObservation(
                record.regime.label,
                1 if record.fusion.score > 0 else -1,
                forward,
            ))
    return tuple(model), tuple(momentum)


def score_observations_by_regime(
    model_observations: Iterable[ScoredObservation],
    baseline_observations: Iterable[ScoredObservation],
    *,
    round_trip_cost_bps: Decimal,
) -> dict:
    """Score model and baseline separately within each observed market regime."""
    model_items = tuple(model_observations)
    baseline_items = tuple(baseline_observations)
    regimes = sorted({item.regime for item in model_items + baseline_items})
    results = {}
    for regime in regimes:
        model = tuple(item for item in model_items if item.regime == regime)
        baseline = tuple(item for item in baseline_items if item.regime == regime)
        results[regime] = {
            "neuromorphic": score_observations(
                model, round_trip_cost_bps=round_trip_cost_bps,
            ),
            "previous_candle_momentum_baseline": score_observations(
                baseline, round_trip_cost_bps=round_trip_cost_bps,
            ),
        }
    return results
