"""Conservative deterministic regime labels for shadow analysis only."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from samer.market.features import MarketFeatures


@dataclass(frozen=True)
class RegimeAssessment:
    label: str
    confidence: Decimal
    valid: bool
    reason_codes: tuple[str, ...]


def classify_regime(
    features: MarketFeatures,
    *,
    trend_threshold_bps: Decimal | str = Decimal("8"),
    high_volatility_bps: Decimal | str = Decimal("20"),
) -> RegimeAssessment:
    trend_threshold = Decimal(str(trend_threshold_bps))
    volatility_threshold = Decimal(str(high_volatility_bps))
    if (not trend_threshold.is_finite() or trend_threshold < 0
            or not volatility_threshold.is_finite() or volatility_threshold < 0):
        raise ValueError("regime thresholds must be finite and non-negative")
    if not features.valid or features.return_bps is None or features.mean_abs_return_bps is None:
        return RegimeAssessment("unknown", Decimal("0"), False,
                                tuple(dict.fromkeys(features.reason_codes + ("insufficient_valid_features",))))
    if features.mean_abs_return_bps >= volatility_threshold:
        label = "high_volatility"
    elif features.return_bps >= trend_threshold:
        label = "uptrend"
    elif features.return_bps <= -trend_threshold:
        label = "downtrend"
    else:
        label = "range"
    # This is a bounded heuristic score, not a calibrated probability.
    strength = abs(features.return_bps) / max(trend_threshold, Decimal("1"))
    confidence = min(Decimal("1"), strength / Decimal("2"))
    if label == "high_volatility":
        confidence = min(Decimal("1"), features.mean_abs_return_bps / max(volatility_threshold, Decimal("1")))
    return RegimeAssessment(label, confidence, True, features.reason_codes)
