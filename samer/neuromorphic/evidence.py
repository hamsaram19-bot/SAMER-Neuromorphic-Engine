"""Independent bounded evidence channels for shadow-only inference."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from samer.market.features import MarketFeatures
from samer.market.regime import RegimeAssessment


@dataclass(frozen=True)
class SpecialistEvidence:
    channel: str
    value: Decimal
    confidence: Decimal
    observed_at_ms: int
    valid_until_ms: int
    reason_codes: tuple[str, ...]


def _bounded(value: Decimal) -> Decimal:
    return max(Decimal("-1"), min(Decimal("1"), value))


def build_specialist_evidence(
    features: MarketFeatures,
    regime: RegimeAssessment,
    *,
    ttl_ms: int = 5_000,
) -> tuple[SpecialistEvidence, ...]:
    """Build trend, liquidity, and volatility evidence without order authority."""
    if ttl_ms <= 0:
        raise ValueError("ttl_ms must be positive")
    observed = features.observed_at_ms
    expiry = observed + ttl_ms
    if not features.valid:
        return tuple(
            SpecialistEvidence(name, Decimal("0"), Decimal("0"), observed, expiry,
                               tuple(dict.fromkeys(features.reason_codes + ("invalid_features",))))
            for name in ("trend", "liquidity", "volatility")
        )

    trend_value = Decimal("0")
    trend_conf = Decimal("0")
    trend_reasons = list(features.reason_codes)
    if features.return_bps is not None:
        trend_value = _bounded(features.return_bps / Decimal("25"))
        trend_conf = min(Decimal("1"), abs(trend_value))
    else:
        trend_reasons.append("return_unavailable")

    total_depth = features.visible_bid_quantity + features.visible_ask_quantity
    liquidity_value = _bounded(features.depth_imbalance)
    liquidity_conf = min(Decimal("1"), abs(features.depth_imbalance))
    liquidity_reasons = list(features.reason_codes)
    if total_depth <= 0:
        liquidity_conf = Decimal("0")
        liquidity_reasons.append("depth_unavailable")

    volatility_value = Decimal("0")
    volatility_conf = Decimal("0")
    volatility_reasons = list(regime.reason_codes)
    if regime.valid and features.mean_abs_return_bps is not None:
        volatility_value = -min(Decimal("1"), features.mean_abs_return_bps / Decimal("50"))
        volatility_conf = regime.confidence
    else:
        volatility_reasons.append("volatility_unavailable")

    return (
        SpecialistEvidence("trend", trend_value, trend_conf, observed, expiry, tuple(dict.fromkeys(trend_reasons))),
        SpecialistEvidence("liquidity", liquidity_value, liquidity_conf, observed, expiry, tuple(dict.fromkeys(liquidity_reasons))),
        SpecialistEvidence("volatility", volatility_value, volatility_conf, observed, expiry, tuple(dict.fromkeys(volatility_reasons))),
    )
