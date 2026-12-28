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



def assess_regime_robustness(
    by_regime_cost_sensitivity: dict,
    *,
    min_observations: int = 30,
) -> dict:
    """Label regime evidence for research review; never creates execution rules.

    A regime is considered cost-robust only when its model net return is positive
    at both 2 and 5 bps. Small samples remain inconclusive. The baseline is
    reported as context, not used to authorize or block trading.
    """
    if min_observations < 1:
        raise ValueError("min_observations must be positive")
    assessments = {}
    for regime, scenarios in sorted(by_regime_cost_sensitivity.items()):
        at_2 = scenarios.get("2", {}).get("neuromorphic", {})
        at_5 = scenarios.get("5", {}).get("neuromorphic", {})
        baseline_2 = scenarios.get("2", {}).get(
            "previous_candle_momentum_baseline", {}
        )
        count_2 = int(at_2.get("observations", 0))
        count_5 = int(at_5.get("observations", 0))
        net_2 = Decimal(str(at_2.get("total_net_bps", "0")))
        net_5 = Decimal(str(at_5.get("total_net_bps", "0")))
        baseline_net_2 = Decimal(str(baseline_2.get("total_net_bps", "0")))
        if min(count_2, count_5) < min_observations:
            status = "insufficient_sample"
            reason = "Not enough model observations for a regime assessment."
        elif net_2 > 0 and net_5 > 0:
            status = "cost_robust_positive"
            reason = "Positive model net return at both 2 and 5 bps assumptions."
        elif net_2 > 0 and net_5 <= 0:
            status = "cost_sensitive"
            reason = "Positive at 2 bps but not at 5 bps; sensitive to execution costs."
        elif net_2 <= 0 and net_5 <= 0:
            status = "negative_in_sample"
            reason = "Non-positive model net return at both 2 and 5 bps assumptions."
        else:
            status = "mixed"
            reason = "Cost scenarios disagree; retain for further investigation."
        assessments[regime] = {
            "status": status,
            "reason": reason,
            "model_observations": count_2,
            "model_total_net_bps_at_2": str(net_2),
            "model_total_net_bps_at_5": str(net_5),
            "baseline_total_net_bps_at_2": str(baseline_net_2),
            "beats_momentum_baseline_at_2bps": net_2 > baseline_net_2,
            "minimum_observations_required": min_observations,
            "execution_effect": "none_shadow_research_only",
        }
    return assessments
