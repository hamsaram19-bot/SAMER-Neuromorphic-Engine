"""Directional OHLCV evidence; volatility is treated as risk, not bearish direction."""
from __future__ import annotations

from decimal import Decimal
from typing import Sequence

from samer.market.historical_data import HistoricalCandle
from samer.market.features import MarketFeatures
from samer.market.regime import RegimeAssessment
from samer.neuromorphic.evidence import SpecialistEvidence
from samer.neuromorphic.replay import ReplayConfig


def _bounded(value: Decimal) -> Decimal:
    return max(Decimal("-1"), min(Decimal("1"), value))


def build_candle_evidence(
    candle: HistoricalCandle,
    prior: Sequence[HistoricalCandle],
    features: MarketFeatures,
    regime: RegimeAssessment,
    *,
    config: ReplayConfig,
) -> tuple[SpecialistEvidence, SpecialistEvidence]:
    """Build multi-horizon trend and volume-confirmation evidence.

    Volatility is used only as a confidence/risk modifier. It never casts a
    directional bearish vote. The volume channel confirms the direction only
    when current volume exceeds a configurable multiple of prior mean volume.
    """
    observed = features.observed_at_ms
    expiry = observed + config.evidence_ttl_ms
    returns: list[tuple[Decimal, Decimal]] = []
    if features.return_bps is not None:
        returns.append((features.return_bps, Decimal("0.50")))
    if len(prior) >= 4:
        base = prior[-4].close
        returns.append(((candle.close - base) / base * Decimal("10000"), Decimal("0.30")))
    if len(prior) >= 16:
        base = prior[-16].close
        returns.append(((candle.close - base) / base * Decimal("10000"), Decimal("0.20")))

    weight_sum = sum((weight for _, weight in returns), Decimal("0"))
    if weight_sum:
        trend_raw = sum((value / scale * weight for (value, weight), scale in zip(
            returns, (Decimal("25"), Decimal("50"), Decimal("100"))
        )), Decimal("0")) / weight_sum
        trend_value = _bounded(trend_raw)
        trend_confidence = min(Decimal("1"), abs(trend_value))
        if regime.label == "high_volatility":
            trend_confidence *= Decimal("0.5")
        trend_reasons = ("multi_horizon_momentum",)
    else:
        trend_value = Decimal("0")
        trend_confidence = Decimal("0")
        trend_reasons = ("insufficient_momentum_history",)

    prior_volumes = [item.volume for item in prior[-32:]]
    average_volume = (
        sum(prior_volumes, Decimal("0")) / Decimal(len(prior_volumes))
        if prior_volumes else Decimal("0")
    )
    volume_ratio = candle.volume / average_volume if average_volume > 0 else None
    if volume_ratio is not None and volume_ratio >= config.volume_surge_ratio and trend_value != 0:
        volume_value = Decimal("1") if trend_value > 0 else Decimal("-1")
        volume_confidence = min(
            Decimal("1"),
            (volume_ratio - config.volume_surge_ratio) / config.volume_surge_ratio
            + Decimal("0.25"),
        )
        volume_reasons = ("above_baseline_volume_confirms_direction",)
    else:
        volume_value = Decimal("0")
        volume_confidence = Decimal("0")
        volume_reasons = ("volume_confirmation_unavailable",)

    return (
        SpecialistEvidence("trend", trend_value, trend_confidence, observed, expiry, trend_reasons),
        SpecialistEvidence("volume", volume_value, volume_confidence, observed, expiry, volume_reasons),
    )
