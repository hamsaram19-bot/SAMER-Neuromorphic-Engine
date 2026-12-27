"""Chronological, shared-parameter calibration for OHLCV shadow signals."""
from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal
from statistics import median
from typing import Mapping, Sequence

from samer.market.historical_data import HistoricalCandle
from samer.neuromorphic.replay import ReplayConfig
from samer.neuromorphic.candle_walk_forward import evaluate_candle_walk_forward
from samer.neuromorphic.walk_forward import WalkForwardConfig, PerformanceMetrics


@dataclass(frozen=True)
class CalibrationCandidate:
    name: str
    replay: ReplayConfig


@dataclass(frozen=True)
class AssetCalibrationScore:
    asset: str
    observations: int
    metrics: PerformanceMetrics


@dataclass(frozen=True)
class CandidateCalibrationScore:
    candidate: CalibrationCandidate
    per_asset: tuple[AssetCalibrationScore, ...]
    median_average_net_bps: Decimal | None
    positive_assets: int
    minimum_candidate_rate: Decimal


@dataclass(frozen=True)
class CalibrationResult:
    selected: CandidateCalibrationScore
    baseline: CandidateCalibrationScore
    passed: bool
    validation_fraction: Decimal
    validation_cost_bps: Decimal
    candidates_evaluated: int
    acceptance_reasons: tuple[str, ...]


def default_calibration_grid() -> tuple[CalibrationCandidate, ...]:
    """Small predeclared grid; no holdout data participates in selection."""
    baseline = ReplayConfig()
    candidates: list[CalibrationCandidate] = [
        CalibrationCandidate("baseline", baseline)
    ]
    for high_vol in (Decimal("15"), Decimal("20"), Decimal("25")):
        for gate in (Decimal("0.15"), Decimal("0.25"), Decimal("0.35")):
            for confidence in (Decimal("0.35"), Decimal("0.50")):
                for volume_ratio in (Decimal("1.05"), Decimal("1.20")):
                    replay = replace(
                        baseline,
                        high_volatility_bps=high_vol,
                        candidate_threshold=gate,
                        minimum_confidence=confidence,
                        volume_surge_ratio=volume_ratio,
                    )
                    name = (
                        f"hv{high_vol}-gate{gate}-conf{confidence}-vol{volume_ratio}"
                    )
                    if replay != baseline:
                        candidates.append(CalibrationCandidate(name, replay))
    # Preserve stable order and remove any accidental duplicate configurations.
    unique: dict[ReplayConfig, CalibrationCandidate] = {}
    for item in candidates:
        unique.setdefault(item.replay, item)
    return tuple(unique.values())


def calibrate_shared_config(
    candles_by_asset: Mapping[str, Sequence[HistoricalCandle]],
    *,
    validation_fraction: Decimal = Decimal("0.70"),
    validation_cost_bps: Decimal = Decimal("10"),
    warmup_bars: int = 96,
    test_window_bars: int = 672,
    candidates: Sequence[CalibrationCandidate] | None = None,
) -> CalibrationResult:
    """Choose one shared config on the first chronological 70% only.

    The final holdout is intentionally not accepted by this function, preventing
    accidental tuning against it. Selection maximizes median per-asset average
    net bps at the conservative caller-declared round-trip cost.
    """
    fraction = Decimal(str(validation_fraction))
    cost = Decimal(str(validation_cost_bps))
    if not fraction.is_finite() or not Decimal("0.5") <= fraction <= Decimal("0.85"):
        raise ValueError("validation_fraction must be between 0.5 and 0.85")
    if not cost.is_finite() or cost < 0:
        raise ValueError("validation_cost_bps must be finite and non-negative")
    if warmup_bars <= 0 or test_window_bars <= 0:
        raise ValueError("warmup and test window must be positive")
    if len(candles_by_asset) < 3:
        raise ValueError("at least three independent assets are required")
    assets = tuple(sorted(candles_by_asset))
    for asset in assets:
        series = tuple(candles_by_asset[asset])
        if len(series) <= warmup_bars + 1:
            raise ValueError(f"not enough validation observations for {asset}")
        if any(c.asset != asset for c in series):
            raise ValueError(f"asset label mismatch for {asset}")
        if any(c.interval != "15m" for c in series):
            raise ValueError(f"only 15m candles are accepted for {asset}")

    grid = tuple(candidates or default_calibration_grid())
    if not grid or len({item.replay for item in grid}) != len(grid):
        raise ValueError("calibration grid must be non-empty and unique")
    if not any(item.replay == ReplayConfig() for item in grid):
        raise ValueError("calibration grid must include the baseline configuration")

    scored: list[CandidateCalibrationScore] = []
    for candidate in grid:
        per_asset: list[AssetCalibrationScore] = []
        values: list[Decimal] = []
        positive = 0
        rates: list[Decimal] = []
        for asset in assets:
            series = tuple(candles_by_asset[asset])
            split = int(Decimal(len(series)) * fraction)
            validation = series[:split]
            report = evaluate_candle_walk_forward(
                validation,
                config=WalkForwardConfig(
                    warmup_bars=warmup_bars,
                    test_window_bars=test_window_bars,
                    round_trip_cost_bps=cost,
                    replay=candidate.replay,
                ),
            )
            metrics = report.metrics
            per_asset.append(AssetCalibrationScore(asset, metrics.observations, metrics))
            rates.append(metrics.candidate_rate)
            if metrics.average_net_bps is not None:
                values.append(metrics.average_net_bps)
                if metrics.average_net_bps > 0:
                    positive += 1
        median_value = median(values) if len(values) == len(assets) else None
        scored.append(CandidateCalibrationScore(
            candidate, tuple(per_asset), median_value, positive,
            min(rates) if rates else Decimal("0"),
        ))

    # Prefer robust median net expectancy, then more positive assets, then
    # broader (but non-zero) coverage. Stable grid order resolves exact ties.
    def key(item: CandidateCalibrationScore):
        score = item.median_average_net_bps
        return (
            score if score is not None else Decimal("-Infinity"),
            item.positive_assets,
            item.minimum_candidate_rate,
        )

    selected = max(scored, key=key)
    baseline = next(item for item in scored if item.candidate.name == "baseline")
    reasons: list[str] = []
    if selected.median_average_net_bps is None or selected.median_average_net_bps <= 0:
        reasons.append("validation_median_net_expectancy_not_positive")
    if selected.positive_assets < 4:
        reasons.append("fewer_than_four_assets_have_positive_validation_expectancy")
    if selected.minimum_candidate_rate < Decimal("0.01"):
        reasons.append("candidate_coverage_below_one_percent_on_at_least_one_asset")
    return CalibrationResult(
        selected, baseline, not reasons, fraction, cost, len(scored), tuple(reasons),
    )
