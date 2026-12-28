"""Predeclared shadow-only sensitivity diagnostics for weak OHLCV assets."""
from __future__ import annotations

from decimal import Decimal
from typing import Iterable

from samer.market.historical_data import HistoricalCandle
from samer.neuromorphic.candle_walk_forward import evaluate_candle_walk_forward
from samer.neuromorphic.replay import ReplayConfig
from samer.neuromorphic.candle_replay import replay_candles_shadow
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



def _nearest_rank_quantiles(values: list[Decimal]) -> dict[str, str | None]:
    if not values:
        return {key: None for key in ("p10", "p25", "p50", "p75", "p90")}
    ordered = sorted(values)
    result = {}
    for key, fraction in (("p10", Decimal("0.10")), ("p25", Decimal("0.25")),
                          ("p50", Decimal("0.50")), ("p75", Decimal("0.75")),
                          ("p90", Decimal("0.90"))):
        rank = max(1, int((fraction * len(ordered)).to_integral_value(rounding="ROUND_CEILING")))
        result[key] = str(ordered[rank - 1])
    return result


def audit_candidate_thresholds(
    records: Iterable[object],
    *,
    thresholds: tuple[Decimal, ...] = (
        Decimal("0.20"), Decimal("0.25"), Decimal("0.30"),
    ),
    minimum_confidence: Decimal = Decimal("0.5"),
) -> dict:
    """Separate score-threshold effects from confidence and evidence availability.

    Replays should be generated with candidate_threshold=0 so this audit sees
    the same underlying fusion scores for every tested threshold.
    """
    values = tuple(Decimal(str(value)) for value in thresholds)
    confidence_floor = Decimal(str(minimum_confidence))
    if not values or any(not value.is_finite() or not 0 <= value <= 1 for value in values):
        raise ValueError("candidate thresholds must be finite and between zero and one")
    if not confidence_floor.is_finite() or not 0 <= confidence_floor <= 1:
        raise ValueError("minimum confidence must be between zero and one")
    if tuple(sorted(set(values))) != values:
        raise ValueError("candidate thresholds must be unique and ascending")

    valid_scores: list[Decimal] = []
    eligible_scores: list[Decimal] = []
    valid_confidences: list[Decimal] = []
    gate_phase_counts: dict[str, int] = {}
    channel_pair_counts: dict[str, int] = {}
    confidence_rejected = 0
    records_count = 0

    for record in records:
        records_count += 1
        gate = getattr(record, "gate", None)
        phase = getattr(gate, "phase", "unavailable")
        gate_phase_counts[phase] = gate_phase_counts.get(phase, 0) + 1
        fusion = record.fusion
        score = Decimal(str(fusion.score))
        confidence = Decimal(str(fusion.confidence))
        if not fusion.valid or score == 0:
            continue
        valid_scores.append(abs(score))
        valid_confidences.append(confidence)
        channels = getattr(fusion, "valid_channels", ())
        if channels:
            label = "+".join(sorted(channels))
            channel_pair_counts[label] = channel_pair_counts.get(label, 0) + 1
        if confidence >= confidence_floor:
            eligible_scores.append(abs(score))
        else:
            confidence_rejected += 1

    counts = {
        str(threshold): sum(score >= threshold for score in eligible_scores)
        for threshold in values
    }
    counts_without_confidence = {
        str(threshold): sum(score >= threshold for score in valid_scores)
        for threshold in values
    }
    bands = {}
    previous = Decimal("0")
    for threshold in values:
        bands[f"({previous},{threshold})"] = sum(
            previous <= score < threshold for score in eligible_scores
        )
        previous = threshold
    return {
        "records": records_count,
        "fusion_valid_nonzero_scores": len(valid_scores),
        "eligible_nonzero_scores": len(eligible_scores),
        "confidence_rejected_count": confidence_rejected,
        "minimum_absolute_score": str(min(valid_scores)) if valid_scores else None,
        "maximum_absolute_score": str(max(valid_scores)) if valid_scores else None,
        "absolute_score_quantiles": _nearest_rank_quantiles(valid_scores),
        "confidence_quantiles": _nearest_rank_quantiles(valid_confidences),
        "candidate_count_by_threshold": counts,
        "candidate_count_by_threshold_without_confidence": counts_without_confidence,
        "score_band_counts": bands,
        "gate_phase_counts": dict(sorted(gate_phase_counts.items())),
        "valid_channel_combinations": dict(sorted(channel_pair_counts.items())),
        "threshold_changes_candidate_count": len(set(counts.values())) > 1,
        "minimum_confidence": str(confidence_floor),
        "note": "Score thresholds are applied to identical valid fusion scores; confidence eligibility is reported separately.",
    }


THRESHOLD_WALK_FORWARD_GRID = (
    Decimal("0.25"), Decimal("0.65"), Decimal("0.70"),
    Decimal("0.80"), Decimal("0.90"), Decimal("1.00"),
)


def evaluate_score_threshold_walk_forward(
    candles: Iterable[HistoricalCandle],
    *,
    costs_bps: tuple[Decimal, ...] = DEFAULT_COSTS_BPS,
    thresholds: tuple[Decimal, ...] = THRESHOLD_WALK_FORWARD_GRID,
    warmup_bars: int = 32,
    test_window_bars: int = 96,
    minimum_confidence: Decimal = Decimal("0.5"),
) -> dict:
    """Compare fixed score floors on identical chronological test folds.

    Only candidate_threshold changes. Volume, confidence, evidence validity,
    warmup, fold boundaries and cost scenarios remain fixed. This is a
    retrospective walk-forward sensitivity on already-reviewed data, not an
    untouched prospective holdout or a parameter-selection procedure.
    """
    events = tuple(candles)
    if not events:
        raise ValueError("candles must not be empty")
    costs = tuple(Decimal(str(value)) for value in costs_bps)
    floors = tuple(Decimal(str(value)) for value in thresholds)
    confidence = Decimal(str(minimum_confidence))
    if not costs or any(not value.is_finite() or value < 0 for value in costs):
        raise ValueError("cost scenarios must be finite and non-negative")
    if not floors or any(not value.is_finite() or not 0 <= value <= 1 for value in floors):
        raise ValueError("score thresholds must be finite and between zero and one")
    if tuple(sorted(set(floors))) != floors:
        raise ValueError("score thresholds must be unique and ascending")
    if not confidence.is_finite() or not 0 <= confidence <= 1:
        raise ValueError("minimum confidence must be between zero and one")
    if warmup_bars <= 0 or test_window_bars <= 0:
        raise ValueError("walk-forward window sizes must be positive")

    results = {}
    for floor in floors:
        cost_results = {}
        replay = ReplayConfig(
            volume_surge_ratio=Decimal("1.2"),
            candidate_threshold=floor,
            minimum_confidence=confidence,
        )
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
        results[str(floor)] = {
            "configuration": {
                "candidate_threshold": str(floor),
                "volume_surge_ratio": "1.2",
                "minimum_confidence": str(confidence),
            },
            "cost_sensitivity_bps": cost_results,
        }

    return {
        "status": "completed",
        "method": "fixed_score_threshold_grid_on_identical_chronological_walk_forward_folds",
        "warmup_bars": warmup_bars,
        "test_window_bars": test_window_bars,
        "cost_scenarios_bps": [str(value) for value in costs],
        "minimum_confidence_fixed": str(confidence),
        "volume_surge_ratio_fixed": "1.2",
        "thresholds": results,
        "selection": "none; thresholds are compared, no winner is selected",
        "model_promotion": False,
        "execution_effect": "none_shadow_research_only",
        "limitations": [
            "The same previously reviewed 30-day sample is reused; this is not an untouched holdout.",
            "Only candidate score threshold varies; confidence stays fixed at 0.5 and volume surge at 1.2.",
            "One next-15m close-to-close interval; not executable fills.",
            "2/5 bps are sensitivity assumptions, not verified Toobit fees or slippage.",
            "Funding, spread, market impact, latency, liquidation and portfolio exposure are excluded.",
            "No parameter fitting, model training, persistence, promotion or live execution occurs.",
        ],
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

    threshold_audit_records = replay_candles_shadow(
        events, config=ReplayConfig(volume_surge_ratio=Decimal("1.2"), candidate_threshold=Decimal("0")),
    )
    threshold_audit = audit_candidate_thresholds(
        threshold_audit_records,
        thresholds=(
            Decimal("0.20"), Decimal("0.25"), Decimal("0.30"),
            Decimal("0.50"), Decimal("0.60"), Decimal("0.65"),
            Decimal("0.70"), Decimal("0.80"), Decimal("0.90"), Decimal("1.00"),
        ),
    )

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
        "candidate_threshold_audit": threshold_audit,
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
