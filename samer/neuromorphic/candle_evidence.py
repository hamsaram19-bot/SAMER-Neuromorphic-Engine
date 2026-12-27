"""Directional OHLCV evidence; volatility is treated as risk, not bearish direction."""
from __future__ import annotations

from decimal import Decimal
from typing import Sequence

from samer.market.historical_data import HistoricalCandle
from samer.market.features import MarketFeatures
from samer.market.regime import RegimeAssessment
from samer.neuromorphic.evidence import SpecialistEvidence
from samer.neuromorphic.multi_timeframe import calculate_multi_timeframe_momentum
from samer.neuromorphic.replay import ReplayConfig


def build_candle_evidence(
    candle: HistoricalCandle,
    prior: Sequence[HistoricalCandle],
    features: MarketFeatures,
    regime: RegimeAssessment,
    *,
    config: ReplayConfig,
) -> tuple[SpecialistEvidence, SpecialistEvidence]:
    """Build multi-timeframe trend and volume-confirmation evidence.

    Direction comes from independently calculated 15m/1h/4h-equivalent
    momentum. Candle volume is only a confirmation proxy; it is not trade
    aggressor flow. Volatility modifies confidence and never votes bearish.
    """
    observed = features.observed_at_ms
    expiry = observed + config.evidence_ttl_ms
    momentum = calculate_multi_timeframe_momentum(candle, prior)
    trend_value = momentum.score
    trend_confidence = min(Decimal("1"), abs(trend_value)) * momentum.agreement
    if regime.label == "high_volatility":
        trend_confidence *= Decimal("0.5")
    trend_reasons = (
        "multi_timeframe_momentum",
        "available_horizons_" + "_".join(str(item) for item in momentum.available_horizons),
    )
    if not momentum.components:
        trend_confidence = Decimal("0")
        trend_reasons += ("insufficient_momentum_history",)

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
        volume_reasons = ("candle_volume_confirms_direction_not_trade_flow",)
    else:
        volume_value = Decimal("0")
        volume_confidence = Decimal("0")
        volume_reasons = ("volume_confirmation_unavailable",)

    return (
        SpecialistEvidence("trend", trend_value, trend_confidence, observed, expiry, trend_reasons),
        SpecialistEvidence("volume", volume_value, volume_confidence, observed, expiry, volume_reasons),
    )
